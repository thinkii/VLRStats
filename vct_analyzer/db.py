"""Base de datos local SQLite.

Cada hilo debe crear su propia instancia de Database (las conexiones de sqlite3
no se comparten entre hilos).
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from .models import SOURCE_PRIORITY, GameRecord, Team, normalize

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS teams(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    tag TEXT, aliases TEXT, vlr_team_id INTEGER, riot_puuids TEXT
);
CREATE TABLE IF NOT EXISTS games(
    game_id TEXT PRIMARY KEY, source TEXT, ext_id TEXT, match_ext_id TEXT,
    map_name TEXT, played_at TEXT, event TEXT, stage TEXT,
    team1 TEXT, team2 TEXT, score1 INTEGER, score2 INTEGER,
    game_index INTEGER, coord_space TEXT, priority INTEGER
);
CREATE TABLE IF NOT EXISTS rounds(
    game_id TEXT, round_num INTEGER, winner TEXT, win_type TEXT, attacker TEXT,
    plant_site TEXT, plant_ms INTEGER, plant_x REAL, plant_y REAL, planter TEXT,
    defuse_ms INTEGER, end_ms INTEGER,
    PRIMARY KEY(game_id, round_num)
);
CREATE TABLE IF NOT EXISTS kills(
    game_id TEXT, round_num INTEGER, time_ms INTEGER,
    killer TEXT, victim TEXT, killer_team TEXT, victim_team TEXT,
    killer_x REAL, killer_y REAL, victim_x REAL, victim_y REAL,
    weapon TEXT, killer_agent TEXT, victim_agent TEXT
);
CREATE INDEX IF NOT EXISTS idx_kills_game ON kills(game_id);
CREATE TABLE IF NOT EXISTS player_stats(
    game_id TEXT, player TEXT, team TEXT, agent TEXT, rounds INTEGER,
    kills INTEGER, deaths INTEGER, assists INTEGER, score INTEGER, damage INTEGER,
    kast REAL, hs_pct REAL, first_kills INTEGER, first_deaths INTEGER,
    PRIMARY KEY(game_id, player)
);
CREATE TABLE IF NOT EXISTS sync_state(
    team_id INTEGER, source TEXT, last_sync TEXT, last_status TEXT,
    PRIMARY KEY(team_id, source)
);
"""

GAME_COLS = [
    "game_id", "source", "ext_id", "match_ext_id", "map_name", "played_at", "event",
    "stage", "team1", "team2", "score1", "score2", "game_index", "coord_space", "priority",
]
ROUND_COLS = [
    "game_id", "round_num", "winner", "win_type", "attacker", "plant_site", "plant_ms",
    "plant_x", "plant_y", "planter", "defuse_ms", "end_ms",
]
KILL_COLS = [
    "game_id", "round_num", "time_ms", "killer", "victim", "killer_team", "victim_team",
    "killer_x", "killer_y", "victim_x", "victim_y", "weapon", "killer_agent", "victim_agent",
]
PLAYER_COLS = [
    "game_id", "player", "team", "agent", "rounds", "kills", "deaths", "assists", "score",
    "damage", "kast", "hs_pct", "first_kills", "first_deaths",
]


def _parse_iso(s: str) -> Optional[datetime]:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._purge_legacy()

    # Sube este número cuando cambie la forma de interpretar los datos de VLR: la próxima
    # vez que se abra la app se borran los mapas de VLR y se vuelven a descargar.
    PARSER_VERSION = "5"

    def get_meta(self, key: str) -> Optional[str]:
        r = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_meta(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?,?)", (key, value))

    def _purge_legacy(self) -> None:
        """Quita datos de demostración y fuerza la redescarga si cambió el intérprete de VLR."""
        self.delete_source("demo")
        if self.get_meta("parser_version") != self.PARSER_VERSION:
            self.delete_source("vlr")
            with self.conn:
                self.conn.execute("DELETE FROM sync_state WHERE source='vlr'")
            self.set_meta("parser_version", self.PARSER_VERSION)

    def close(self) -> None:
        self.conn.close()

    # ------------------------------------------------------------------ equipos
    @staticmethod
    def _row_to_team(r: sqlite3.Row) -> Team:
        return Team(
            id=r["id"],
            name=r["name"],
            tag=r["tag"] or "",
            aliases=json.loads(r["aliases"] or "[]"),
            vlr_team_id=r["vlr_team_id"],
            riot_puuids=json.loads(r["riot_puuids"] or "[]"),
        )

    def list_teams(self) -> list[Team]:
        rows = self.conn.execute("SELECT * FROM teams ORDER BY name COLLATE NOCASE").fetchall()
        return [self._row_to_team(r) for r in rows]

    def get_team(self, name: str) -> Optional[Team]:
        r = self.conn.execute("SELECT * FROM teams WHERE name = ?", (name,)).fetchone()
        return self._row_to_team(r) if r else None

    def save_team(self, team: Team) -> int:
        vals = (
            team.name, team.tag, json.dumps(team.aliases, ensure_ascii=False),
            team.vlr_team_id, json.dumps(team.riot_puuids),
        )
        with self.conn:
            if team.id is None:
                cur = self.conn.execute(
                    "INSERT INTO teams(name, tag, aliases, vlr_team_id, riot_puuids) "
                    "VALUES (?,?,?,?,?)",
                    vals,
                )
                team.id = cur.lastrowid
            else:
                self.conn.execute(
                    "UPDATE teams SET name=?, tag=?, aliases=?, vlr_team_id=?, riot_puuids=? "
                    "WHERE id=?",
                    vals + (team.id,),
                )
        return int(team.id)

    def delete_team(self, team_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM teams WHERE id=?", (team_id,))
            self.conn.execute("DELETE FROM sync_state WHERE team_id=?", (team_id,))

    def delete_team_data(self, team: Team, remove_team: bool = False) -> dict[str, int]:
        """Borra todos los mapas, rondas, bajas y estadísticas de un equipo. Los mapas que
        también pertenecen a OTRO equipo que sigues (p. ej. un Vitality–KOI) se conservan."""
        keys = team.name_keys() - {""}
        others: set[str] = set()
        for t in self.list_teams():
            if t.id != team.id:
                others |= t.name_keys()
        ids, kept = [], 0
        for gid, t1, t2 in self.conn.execute("SELECT game_id, team1, team2 FROM games").fetchall():
            n1, n2 = normalize(t1), normalize(t2)
            if n1 in keys or n2 in keys:
                if n1 in others or n2 in others:
                    kept += 1
                else:
                    ids.append(gid)
        for gid in ids:
            self.delete_game(gid)
        with self.conn:
            if team.id is not None:
                self.conn.execute("DELETE FROM sync_state WHERE team_id=?", (team.id,))
        if remove_team and team.id is not None:
            self.delete_team(team.id)
        return {"borrados": len(ids), "compartidos": kept}

    # ------------------------------------------------------------------ partidas
    def has_game(self, game_id: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM games WHERE game_id=?", (game_id,)
        ).fetchone() is not None

    def has_match(self, source: str, match_ext_id: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM games WHERE source=? AND match_ext_id=? LIMIT 1",
            (source, match_ext_id),
        ).fetchone() is not None

    def find_duplicate(self, g: GameRecord) -> Optional[sqlite3.Row]:
        """Busca el mismo mapa ya guardado desde otra fuente.

        Criterio: mismo mapa, mismo marcador, fechas a menos de 36 h y algún equipo en común.
        """
        rows = self.conn.execute(
            "SELECT * FROM games WHERE lower(map_name)=lower(?) AND source != ? AND "
            "((score1=? AND score2=?) OR (score1=? AND score2=?))",
            (g.map_name, g.source, g.score1, g.score2, g.score2, g.score1),
        ).fetchall()
        mine = {normalize(g.team1), normalize(g.team2)} - {""}
        t0 = _parse_iso(g.played_at)
        for r in rows:
            theirs = {normalize(r["team1"]), normalize(r["team2"])} - {""}
            if not (mine & theirs):
                continue
            t1 = _parse_iso(r["played_at"])
            if t0 and t1 and abs((t0 - t1).total_seconds()) > 36 * 3600:
                continue
            return r
        return None

    def delete_game(self, game_id: str) -> None:
        with self.conn:
            for t in ("rounds", "kills", "player_stats", "games"):
                self.conn.execute(f"DELETE FROM {t} WHERE game_id=?", (game_id,))

    def delete_source(self, source: str) -> int:
        ids = [r[0] for r in self.conn.execute(
            "SELECT game_id FROM games WHERE source=?", (source,)
        )]
        for gid in ids:
            self.delete_game(gid)
        return len(ids)

    def add_game(self, g: GameRecord) -> str:
        """Guarda un mapa. Devuelve: added | replaced | skipped."""
        gid = g.game_id
        status = "added"
        priority = SOURCE_PRIORITY.get(g.source, 0)
        if self.has_game(gid):
            self.delete_game(gid)
            status = "replaced"
        else:
            dup = self.find_duplicate(g)
            if dup is not None:
                if dup["priority"] >= priority:
                    return "skipped"
                self.delete_game(dup["game_id"])
                status = "replaced"
        self._insert(g, priority)
        return status

    def _insert(self, g: GameRecord, priority: int) -> None:
        grow = (
            g.game_id, g.source, g.ext_id, g.match_ext_id or g.ext_id, g.map_name, g.played_at,
            g.event, g.stage, g.team1, g.team2, g.score1, g.score2, g.game_index,
            g.coord_space, priority,
        )
        with self.conn:
            self.conn.execute(
                f"INSERT INTO games({','.join(GAME_COLS)}) VALUES ({','.join('?' * len(GAME_COLS))})",
                grow,
            )
            self.conn.executemany(
                f"INSERT OR REPLACE INTO rounds({','.join(ROUND_COLS)}) "
                f"VALUES ({','.join('?' * len(ROUND_COLS))})",
                [(g.game_id,) + tuple(asdict(r)[c] for c in ROUND_COLS[1:]) for r in g.rounds],
            )
            self.conn.executemany(
                f"INSERT INTO kills({','.join(KILL_COLS)}) VALUES ({','.join('?' * len(KILL_COLS))})",
                [(g.game_id,) + tuple(asdict(k)[c] for c in KILL_COLS[1:]) for k in g.kills],
            )
            self.conn.executemany(
                f"INSERT OR REPLACE INTO player_stats({','.join(PLAYER_COLS)}) "
                f"VALUES ({','.join('?' * len(PLAYER_COLS))})",
                [(g.game_id,) + tuple(asdict(p)[c] for c in PLAYER_COLS[1:]) for p in g.players],
            )

    # ------------------------------------------------------------------ lecturas
    def _df(self, sql: str, params: Iterable = ()) -> pd.DataFrame:
        return pd.read_sql_query(sql, self.conn, params=list(params))

    def games_df(self) -> pd.DataFrame:
        return self._df("SELECT * FROM games")

    def _by_games(self, table: str, game_ids: list[str], cols: list[str]) -> pd.DataFrame:
        if not game_ids:
            return pd.DataFrame(columns=cols)
        parts = []
        for i in range(0, len(game_ids), 500):
            chunk = game_ids[i:i + 500]
            q = f"SELECT * FROM {table} WHERE game_id IN ({','.join('?' * len(chunk))})"
            parts.append(self._df(q, chunk))
        return pd.concat(parts, ignore_index=True)

    def rounds_df(self, game_ids: list[str]) -> pd.DataFrame:
        return self._by_games("rounds", game_ids, ROUND_COLS)

    def kills_df(self, game_ids: list[str]) -> pd.DataFrame:
        return self._by_games("kills", game_ids, KILL_COLS)

    def players_df(self, game_ids: list[str]) -> pd.DataFrame:
        return self._by_games("player_stats", game_ids, PLAYER_COLS)

    def counts(self) -> dict[str, int]:
        return {
            t: self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("games", "rounds", "kills", "player_stats")
        }

    # ------------------------------------------------------------------ sincronización
    def get_sync_state(self, team_id: int, source: str) -> tuple[Optional[str], str]:
        r = self.conn.execute(
            "SELECT last_sync, last_status FROM sync_state WHERE team_id=? AND source=?",
            (team_id, source),
        ).fetchone()
        return (r["last_sync"], r["last_status"] or "") if r else (None, "")

    def set_sync_state(self, team_id: int, source: str, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO sync_state(team_id, source, last_sync, last_status) "
                "VALUES (?,?,?,?)",
                (team_id, source, now, status),
            )
