"""Rendimiento de jugadores y resumen del equipo."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .dataset import TeamDataset
from .duels import first_duel_overview

PLAYER_COLS = ["jugador", "mapas", "rondas", "kills", "muertes", "kd", "kpr", "primeras_bajas",
               "primeras_muertes", "acs", "adr", "kast", "hs_pct"]


def _wavg(values: pd.Series, weights: pd.Series) -> float:
    m = values.notna() & (weights > 0)
    return float(np.average(values[m], weights=weights[m])) if m.any() else float("nan")


def player_table(ds: TeamDataset) -> pd.DataFrame:
    """Por jugador. Kills/muertes/primeras bajas salen de los eventos; ACS, ADR, KAST y HS%
    de las estadísticas por jugador cuando la fuente las incluye."""
    k = ds.kills
    kills = k[k["killer_is_me"]].groupby("killer").size()
    deaths = k[k["victim_is_me"]].groupby("victim").size()
    fk = k[k["killer_is_me"] & k["is_first"]].groupby("killer").size()
    fd = k[k["victim_is_me"] & k["is_first"]].groupby("victim").size()

    p = ds.players
    names = set(kills.index) | set(deaths.index) | set(p["player"] if not p.empty else [])
    rows = []
    for n in sorted(names):
        ps = p[p["player"] == n] if not p.empty else p
        rounds = int(ps["rounds"].sum()) if len(ps) else 0
        # Si no hay estadísticas por jugador, se aproximan las rondas con las del equipo
        kn = int(kills.get(n, 0))
        dn = int(deaths.get(n, 0))
        if not rounds:
            games = k[(k["killer"] == n) | (k["victim"] == n)]["game_id"].unique()
            rounds = int(ds.rounds["game_id"].isin(games).sum())
        w = ps["rounds"].astype(float) if len(ps) else pd.Series(dtype=float)
        acs = float(ps["score"].sum() / rounds) if len(ps) and ps["score"].notna().all() and rounds else np.nan
        adr = float(ps["damage"].sum() / rounds) if len(ps) and ps["damage"].notna().all() and rounds else np.nan
        rows.append({
            "jugador": n, "mapas": int(ps["game_id"].nunique()) if len(ps) else int(
                k[(k["killer"] == n) | (k["victim"] == n)]["game_id"].nunique()),
            "rondas": rounds, "kills": kn, "muertes": dn,
            "kd": kn / dn if dn else float("nan"),
            "kpr": kn / rounds if rounds else float("nan"),
            "primeras_bajas": int(fk.get(n, 0)), "primeras_muertes": int(fd.get(n, 0)),
            "acs": acs, "adr": adr,
            "kast": _wavg(ps["kast"], w) if len(ps) else float("nan"),
            "hs_pct": _wavg(ps["hs_pct"], w) if len(ps) else float("nan"),
        })
    if not rows:
        return pd.DataFrame(columns=PLAYER_COLS)
    return pd.DataFrame(rows, columns=PLAYER_COLS).sort_values("kills", ascending=False).reset_index(drop=True)


def team_summary(ds: TeamDataset) -> dict[str, float]:
    if ds.empty:
        return {}
    r = ds.rounds
    a, d = r[r["me_side"] == "atk"], r[r["me_side"] == "def"]
    pistol = r[r["round_num"].isin([1, 13])]
    out = {
        "mapas": len(ds.games),
        "mapas_ganados": int(ds.games["won"].sum()),
        "win_mapa_pct": 100 * ds.games["won"].mean(),
        "rondas": len(r),
        "win_ronda_pct": 100 * r["me_won"].mean() if len(r) else float("nan"),
        "win_ataque_pct": 100 * a["me_won"].mean() if len(a) else float("nan"),
        "win_defensa_pct": 100 * d["me_won"].mean() if len(d) else float("nan"),
        "win_pistol_pct": 100 * pistol["me_won"].mean() if len(pistol) else float("nan"),
        "plant_pct": 100 * a["planted"].mean() if len(a) else float("nan"),
    }
    out.update({k: v for k, v in first_duel_overview(ds).items() if k != "rondas_con_duelo"})
    return out


def map_summary(ds: TeamDataset, map_name: str) -> dict:
    """Resumen muy corto de un mapa: partidos, rondas, bandos, primeras bajas y plants."""
    sub = ds.filter(map_name=map_name)
    if sub.empty:
        return {}
    r = sub.rounds
    a, d = r[r["me_side"] == "atk"], r[r["me_side"] == "def"]
    f = sub.kills[sub.kills["is_first"]]
    games = sub.games.sort_values("played_at")
    return {
        "jugados": len(games), "ganados": int(games["won"].sum()),
        "win_pct": 100 * games["won"].mean(),
        "win_ronda_pct": 100 * r["me_won"].mean() if len(r) else float("nan"),
        "win_ataque_pct": 100 * a["me_won"].mean() if len(a) else float("nan"),
        "win_defensa_pct": 100 * d["me_won"].mean() if len(d) else float("nan"),
        "atk_won": int(a["me_won"].sum()), "atk_n": len(a),
        "def_won": int(d["me_won"].sum()), "def_n": len(d),
        "fk_pct": 100 * f["killer_is_me"].mean() if len(f) else float("nan"),
        "plant_pct": 100 * a["planted"].mean() if len(a) else float("nan"),
        "partidos": [(g["opp"], int(g["me_score"]), int(g["opp_score"]), bool(g["won"]))
                     for _, g in games.iterrows()],
    }
