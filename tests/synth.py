"""Datos SINTÉTICOS de demostración (no son partidos reales).

Sirven para probar la interfaz y las pruebas automáticas sin conexión. Se guardan con
source="demo" y se pueden borrar desde la app. Los nombres de jugadores son ficticios.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from vct_analyzer.models import GameRecord, KillRec, PlayerStat, RoundRec

# Puntos calientes en coordenadas de minimapa (0..1): (u, v, sigma)
_SPOTS = {
    "A": (0.76, 0.24, 0.05), "B": (0.24, 0.24, 0.05), "mid": (0.5, 0.5, 0.07),
    "a_main": (0.78, 0.55, 0.05), "b_main": (0.22, 0.55, 0.05),
    "atk_spawn": (0.5, 0.88, 0.05), "def_spawn": (0.5, 0.12, 0.04),
}
MAPS = ["Ascent", "Haven", "Split", "Lotus", "Bind", "Sunset"]


def _pt(rng, name: str) -> tuple[float, float]:
    u, v, s = _SPOTS[name]
    return float(np.clip(rng.normal(u, s), 0, 1)), float(np.clip(rng.normal(v, s), 0, 1))


def make_demo_games(team: str = "Team Vitality", n_games: int = 14, seed: int = 7) -> list[GameRecord]:
    rng = np.random.default_rng(seed)
    mine = [f"DemoJugador{i}" for i in range(1, 6)]
    start = datetime(2026, 3, 1, 18, 0, tzinfo=timezone.utc)
    games: list[GameRecord] = []
    for gi in range(n_games):
        opp = f"Rival Demo {gi % 4 + 1}"
        opp_players = [f"{opp[-6:]}_P{i}" for i in range(1, 6)]
        mapn = MAPS[gi % len(MAPS)]
        first_atk = team if rng.random() < 0.5 else opp
        rounds: list[RoundRec] = []
        kills: list[KillRec] = []
        score = {team: 0, opp: 0}
        stat = {p: {"k": 0, "d": 0, "a": 0, "score": 0, "dmg": 0, "t": team if p in mine else opp}
                for p in mine + opp_players}
        n = 0
        while max(score.values()) < 13:
            n += 1
            atk = first_atk if n <= 12 else (opp if first_atk == team else team)
            dfn = opp if atk == team else team
            site = rng.choice(["A", "B", ""], p=[0.4, 0.3, 0.3] if atk == team else [0.3, 0.4, 0.3])
            plant_ms = int(np.clip(rng.normal(52_000, 13_000), 22_000, 92_000)) if site else None
            p_atk = (0.58 if site else 0.28) + (0.06 if atk == team else -0.02)
            atk_wins = rng.random() < p_atk
            winner = atk if atk_wins else dfn
            if site and atk_wins:
                wt = "detonate" if rng.random() < 0.5 else "elimination"
            elif site:
                wt = "defuse" if rng.random() < 0.5 else "elimination"
            else:
                wt = "elimination" if atk_wins or rng.random() < 0.7 else "time"
            score[winner] += 1
            planter = None
            if site:
                planter = rng.choice(mine if atk == team else opp_players)
            px, py = _SPOTS[site][:2] if site else (None, None)
            rounds.append(RoundRec(
                round_num=n, winner=winner, win_type=wt, attacker=atk,
                plant_site=site or None, plant_ms=plant_ms, plant_x=px, plant_y=py,
                planter=str(planter) if planter else None,
            ))
            # bajas
            total = int(rng.integers(5, 10))
            t = int(rng.integers(12_000, 30_000))
            for _ in range(total):
                t += int(rng.integers(2_000, 12_000))
                t = min(t, 95_000)
                win_k = rng.random() < 0.58
                kt = winner if win_k else (dfn if winner == atk else atk)
                vt = dfn if kt == atk else atk
                kp = mine if kt == team else opp_players
                vp = mine if vt == team else opp_players
                killer, victim = str(rng.choice(kp)), str(rng.choice(vp))
                k_atk = kt == atk
                # atacantes: zonas de entrada; defensores: cerca de sus sitios
                kspot = rng.choice(["mid", "a_main", "b_main", "A", "B"] if k_atk else ["A", "B", "mid", "def_spawn"])
                vspot = rng.choice(["a_main", "b_main", "mid", "A", "B"] if k_atk else ["A", "B", "mid", "atk_spawn"])
                kx, ky = _pt(rng, kspot)
                vx, vy = _pt(rng, vspot)
                kills.append(KillRec(
                    round_num=n, time_ms=t, killer=killer, victim=victim, killer_team=kt,
                    victim_team=vt, killer_x=kx, killer_y=ky, victim_x=vx, victim_y=vy,
                    weapon="Vandal" if rng.random() < 0.6 else "Phantom",
                ))
                stat[killer]["k"] += 1
                stat[victim]["d"] += 1
                stat[killer]["score"] += 200 + int(rng.integers(0, 80))
                stat[killer]["dmg"] += 150
        for p, s in stat.items():
            s["score"] += int(rng.integers(40, 200)) * n // 2
            s["dmg"] += int(rng.integers(60, 120)) * n // 2
        players = [
            PlayerStat(player=p, team=s["t"], agent="", rounds=n, kills=s["k"], deaths=s["d"],
                       assists=int(rng.integers(0, 12)), score=s["score"], damage=s["dmg"],
                       kast=float(rng.uniform(62, 82)), hs_pct=float(rng.uniform(18, 34)))
            for p, s in stat.items()
        ]
        games.append(GameRecord(
            source="demo", ext_id=f"demo-{gi}", match_ext_id=f"demo-m{gi // 2}", map_name=mapn,
            team1=team, team2=opp, score1=score[team], score2=score[opp],
            played_at=(start + timedelta(days=3 * gi)).isoformat(timespec="seconds"),
            event="DEMO (datos sintéticos)", stage="Demo", game_index=gi % 2 + 1,
            coord_space="unit", rounds=rounds, kills=kills, players=players,
        ))
    return games
