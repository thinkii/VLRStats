"""Rendimiento por mapa."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .dataset import TeamDataset

def map_pool(ds: TeamDataset) -> pd.DataFrame:
    cols = ["mapa", "jugados", "ganados", "win_pct", "dif_rondas", "atk_win_pct", "def_win_pct"]
    if ds.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for m, g in ds.games.groupby("map_name"):
        r = ds.rounds[ds.rounds["map_name"] == m]
        a, d = r[r["me_side"] == "atk"], r[r["me_side"] == "def"]
        rows.append({
            "mapa": m, "jugados": len(g), "ganados": int(g["won"].sum()),
            "win_pct": 100 * g["won"].mean(),
            "dif_rondas": int(g["me_score"].sum() - g["opp_score"].sum()),
            "atk_win_pct": 100 * a["me_won"].mean() if len(a) else np.nan,
            "def_win_pct": 100 * d["me_won"].mean() if len(d) else np.nan,
        })
    return pd.DataFrame(rows, columns=cols).sort_values("jugados", ascending=False).reset_index(drop=True)
