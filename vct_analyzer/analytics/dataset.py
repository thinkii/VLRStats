"""Construye las tablas de análisis (desde el punto de vista de un equipo)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from ..db import Database
from ..maps import ORIENT_LABELS, MapCatalog, MapGeometry, detect_orientation, mask_orientation
from ..models import Team, normalize
from ..window import PER_MAP, last_per_map

SPIKE_MS = 45_000  # duración de la spike
ROUND_MS = 100_000  # tiempo de ronda


@dataclass
class TeamDataset:
    team: Team
    games: pd.DataFrame
    rounds: pd.DataFrame
    kills: pd.DataFrame
    players: pd.DataFrame
    geometries: dict[str, MapGeometry] = field(default_factory=dict)
    catalog: Optional[MapCatalog] = None
    window_label: str = ""
    orientation: dict = field(default_factory=dict)  # mapa -> (giro, estado)

    @property
    def empty(self) -> bool:
        return self.games.empty

    def maps(self) -> list[str]:
        return sorted(self.games["map_name"].dropna().unique()) if not self.empty else []

    def events(self) -> list[str]:
        if self.empty:
            return []
        return sorted(e for e in self.games["event"].dropna().unique() if e)

    def filter(self, map_name: Optional[str] = None, side: Optional[str] = None,
               event: Optional[str] = None, last_n: Optional[int] = None) -> "TeamDataset":
        """Subconjunto. side: 'atk' | 'def' | None (afecta a rondas y bajas)."""
        g = self.games
        if map_name:
            g = g[g["map_name"] == map_name]
        if event:
            g = g[g["event"] == event]
        if last_n:
            g = g.sort_values("played_at").tail(last_n)
        ids = set(g["game_id"])
        r = self.rounds[self.rounds["game_id"].isin(ids)]
        k = self.kills[self.kills["game_id"].isin(ids)]
        if side:
            r = r[r["me_side"] == side]
            k = k[k["me_side"] == side]
        p = self.players[self.players["game_id"].isin(ids)]
        return TeamDataset(self.team, g, r, k, p, self.geometries, self.catalog,
                           self.window_label, self.orientation)


def _norm_series(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(object).map(normalize)


def build_dataset(db: Database, team: Team, catalog: Optional[MapCatalog] = None,
                  now=None, windowed: bool = True) -> TeamDataset:
    games = db.games_df()
    cols_g = ["game_id", "map_name", "played_at", "event", "stage", "opp", "me", "me_key",
              "me_score", "opp_score", "won", "coord_space", "source", "game_index"]
    if games.empty:
        return _empty(team, catalog)
    keys = team.name_keys()
    k1 = _norm_series(games["team1"]).isin(keys)
    k2 = _norm_series(games["team2"]).isin(keys)
    games = games[k1 | k2].copy()
    if games.empty:
        return _empty(team, catalog)
    first = k1[games.index].to_numpy()
    games["me"] = np.where(first, games["team1"], games["team2"])
    games["opp"] = np.where(first, games["team2"], games["team1"])
    games["me_score"] = np.where(first, games["score1"], games["score2"])
    games["opp_score"] = np.where(first, games["score2"], games["score1"])
    games["won"] = games["me_score"] > games["opp_score"]
    games["me_key"] = _norm_series(games["me"])
    label = ""
    if windowed:
        games = last_per_map(games, PER_MAP)
        label = f"últimos {PER_MAP} de cada mapa"
        if games.empty:
            return _empty(team, catalog)
    games = games.sort_values(["played_at", "game_index"]).reset_index(drop=True)
    games = games[cols_g]
    ids = list(games["game_id"])
    g_small = games[["game_id", "map_name", "played_at", "me", "me_key", "coord_space"]]

    # ------------------------------------------------------------- rondas
    rounds = db.rounds_df(ids)
    rounds = rounds.merge(g_small, on="game_id", how="inner")
    for c in ("attacker", "plant_site", "winner", "win_type"):
        rounds[c] = rounds[c].fillna("").astype(object)
    win_key = _norm_series(rounds["winner"])
    att_key = _norm_series(rounds["attacker"])
    rounds["me_won"] = win_key == rounds["me_key"]
    rounds["me_side"] = np.select(
        [att_key == rounds["me_key"], (att_key != "") & (att_key != rounds["me_key"])],
        ["atk", "def"], default="",
    )
    rounds["me_side"] = rounds["me_side"].replace("", None)
    rounds["planted"] = rounds["plant_site"] != ""
    last_kill = (
        db.kills_df(ids).groupby(["game_id", "round_num"])["time_ms"].max().rename("last_kill_ms")
        if ids else pd.Series(dtype=float, name="last_kill_ms")
    )
    rounds = rounds.merge(last_kill.reset_index(), on=["game_id", "round_num"], how="left")
    rounds["end_ms_calc"] = _round_end(rounds)

    # ------------------------------------------------------------- bajas
    kills = db.kills_df(ids)
    kills = kills.merge(g_small[["game_id", "map_name", "me_key", "coord_space"]],
                        on="game_id", how="inner")
    kills = kills.merge(
        rounds[["game_id", "round_num", "me_side", "me_won"]], on=["game_id", "round_num"], how="left"
    )
    kills["killer_is_me"] = _norm_series(kills["killer_team"]) == kills["me_key"]
    kills["victim_is_me"] = _norm_series(kills["victim_team"]) == kills["me_key"]
    kills = kills.sort_values(["game_id", "round_num", "time_ms"], kind="stable").reset_index(drop=True)
    kills["is_first"] = ~kills.duplicated(["game_id", "round_num"])
    kills["is_op"] = kills["weapon"].fillna("").astype(str).str.contains("operator", case=False)
    # Rondas en las que cada jugador de mi equipo consiguió al menos una baja con Operator
    op_users = kills[kills["is_op"] & kills["killer_is_me"]][["game_id", "round_num", "killer"]].drop_duplicates()
    op_users = op_users.rename(columns={"killer": "victim"}).assign(op_user_round=True)
    kills = kills.merge(op_users, on=["game_id", "round_num", "victim"], how="left")
    kills["op_user_round"] = kills["op_user_round"].fillna(False).astype(bool) & kills["victim_is_me"]

    # ------------------------------------------------------------- geometría y zonas
    geoms: dict[str, MapGeometry] = {}
    orientation: dict = {}
    for c in ("ku", "kv", "vu", "vv"):
        kills[c] = np.nan
    kills["zone_k"] = ""
    kills["zone_v"] = ""
    for c in ("pu", "pv"):
        rounds[c] = np.nan
    rounds["zone_p"] = ""
    for map_name in sorted(set(kills["map_name"]) | set(rounds["map_name"])):
        pts = []
        for df, xc, yc in ((kills, "killer_x", "killer_y"), (kills, "victim_x", "victim_y"),
                           (rounds, "plant_x", "plant_y")):
            m = df[df["map_name"] == map_name]
            m = m[m["coord_space"] == "riot"]
            pts.append(m[[xc, yc]].to_numpy(dtype=float))
        sample = np.vstack(pts) if pts else np.empty((0, 2))
        info = catalog.get(map_name) if catalog else None
        orient, ostate = 0, "sin datos"
        km_u = kills[(kills["map_name"] == map_name) & (kills["coord_space"] == "unit")]
        if len(km_u) or (rounds["map_name"] == map_name).any():
            pl = rounds[(rounds["map_name"] == map_name) & (rounds["coord_space"] == "unit")
                        & (rounds["plant_site"] != "")]
            pl = pd.DataFrame({"site": pl["plant_site"], "x": pl["plant_x"].astype(float),
                               "y": pl["plant_y"].astype(float)}).dropna()
            orient, ostate, _ = detect_orientation(info, pl)
            if ostate != "auto":
                pts_uv = np.vstack([km_u[["victim_x", "victim_y"]].to_numpy(float),
                                    km_u[["killer_x", "killer_y"]].to_numpy(float)]) \
                    if len(km_u) else np.empty((0, 2))
                orient, ostate, _ = mask_orientation(info, pts_uv)
        orientation[map_name] = (orient, ostate)
        geom = MapGeometry(info, sample, orient)
        geoms[map_name] = geom
        for space in ("riot", "unit"):
            km = (kills["map_name"] == map_name) & (kills["coord_space"] == space)
            if km.any():
                sub = kills.loc[km]
                u, v = geom.to_uv(sub["killer_x"], sub["killer_y"], space)
                kills.loc[km, "ku"], kills.loc[km, "kv"] = u, v
                u, v = geom.to_uv(sub["victim_x"], sub["victim_y"], space)
                kills.loc[km, "vu"], kills.loc[km, "vv"] = u, v
                kills.loc[km, "zone_k"] = geom.zones(sub["killer_x"], sub["killer_y"], space)
                kills.loc[km, "zone_v"] = geom.zones(sub["victim_x"], sub["victim_y"], space)
            rm = (rounds["map_name"] == map_name) & (rounds["coord_space"] == space)
            if rm.any():
                sub = rounds.loc[rm]
                u, v = geom.to_uv(sub["plant_x"], sub["plant_y"], space)
                rounds.loc[rm, "pu"], rounds.loc[rm, "pv"] = u, v
                rounds.loc[rm, "zone_p"] = geom.zones(sub["plant_x"], sub["plant_y"], space)

    players = db.players_df(ids).merge(
        g_small[["game_id", "map_name", "played_at", "me_key"]], on="game_id", how="inner"
    )
    players = players[_norm_series(players["team"]) == players["me_key"]].copy()
    return TeamDataset(team, games, rounds, kills, players, geoms, catalog, label, orientation)


def _round_end(r: pd.DataFrame) -> pd.Series:
    """Fin de ronda en ms: dato directo o, si falta, derivado del tipo de victoria."""
    end = r["end_ms"].astype(float)
    plant = r["plant_ms"].astype(float)
    defuse = r["defuse_ms"].astype(float)
    last = r["last_kill_ms"].astype(float)
    wt = r["win_type"]
    derived = np.select(
        [(wt == "detonate") & plant.notna(), (wt == "defuse") & defuse.notna(),
         wt == "elimination", wt == "time"],
        [plant + SPIKE_MS, defuse, last, ROUND_MS],
        default=np.nan,
    )
    return end.where(end.notna(), pd.Series(derived, index=r.index))


def _empty(team: Team, catalog: Optional[MapCatalog]) -> TeamDataset:
    def frame(cols: list[str], bools: tuple[str, ...] = ()) -> pd.DataFrame:
        df = pd.DataFrame({c: pd.Series(dtype=bool if c in bools else object) for c in cols})
        return df

    return TeamDataset(
        team,
        frame(["game_id", "map_name", "played_at", "event", "stage", "opp", "me", "me_key",
               "me_score", "opp_score", "won", "coord_space", "source", "game_index"], ("won",)),
        frame(["game_id", "round_num", "map_name", "me_won", "me_side", "planted", "plant_site",
               "plant_ms", "end_ms_calc", "win_type", "pu", "pv", "zone_p", "planter"],
              ("me_won", "planted")),
        frame(["game_id", "round_num", "time_ms", "map_name", "killer", "victim", "killer_is_me",
               "victim_is_me", "is_first", "me_side", "me_won", "ku", "kv", "vu", "vv",
               "zone_k", "zone_v", "weapon", "is_op", "op_user_round"],
              ("killer_is_me", "victim_is_me", "is_first", "me_won", "is_op", "op_user_round")),
        frame(["game_id", "player", "rounds", "kills", "deaths", "assists", "score", "damage",
               "kast", "hs_pct", "map_name"]),
        {}, catalog,
    )
