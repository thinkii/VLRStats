"""Victoria de ronda según sitio de plant y tiempos de plant."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .dataset import TeamDataset

BUCKETS = [0, 30, 50, 70, 1000]
BUCKET_LABELS = ["≤30 s", "30–50 s", "50–70 s", ">70 s"]


def _site_table(r: pd.DataFrame) -> pd.DataFrame:
    cols = ["sitio", "rondas", "ganadas", "win_pct", "reparto_pct"]
    r = r[r["planted"]]  # solo rondas con plant: no se muestra nada de «sin plant»
    if r.empty:
        return pd.DataFrame(columns=cols)
    g = r.assign(sitio=r["plant_site"]).groupby("sitio").agg(rondas=("me_won", "size"), ganadas=("me_won", "sum"))
    g["ganadas"] = g["ganadas"].astype(int)
    g["win_pct"] = 100 * g["ganadas"] / g["rondas"]
    g["reparto_pct"] = 100 * g["rondas"] / g["rondas"].sum()
    order = {"A": 0, "B": 1, "C": 2}
    g = g.reset_index()
    g["_o"] = g["sitio"].map(lambda x: order.get(x, 9))
    return g.sort_values("_o").drop(columns="_o")[cols].reset_index(drop=True)


def plant_analysis(ds: TeamDataset) -> dict:
    """Devuelve un diccionario con:
    attack   -> tabla por sitio donde planta el equipo (solo rondas con plant)
    defense  -> tabla por sitio donde planta el rival (solo rondas con plant)
    timing   -> una fila por plant propio: plant_s, fin_s, post_plant_s, ganada
    buckets  -> % de victoria según el momento del plant
    summary  -> medias y medianas
    """
    atk = ds.rounds[ds.rounds["me_side"] == "atk"]
    dfn = ds.rounds[ds.rounds["me_side"] == "def"]

    mine = atk[atk["planted"] & atk["plant_ms"].notna()].copy()
    timing = pd.DataFrame({
        "plant_s": mine["plant_ms"].astype(float) / 1000,
        "fin_s": mine["end_ms_calc"].astype(float) / 1000,
        "ganada": mine["me_won"].astype(bool),
        "sitio": mine["plant_site"],
    })
    timing["post_plant_s"] = timing["fin_s"] - timing["plant_s"]
    timing.loc[timing["post_plant_s"] < 0, "post_plant_s"] = np.nan

    if timing.empty:
        buckets = pd.DataFrame(columns=["momento", "rondas", "win_pct"])
    else:
        b = pd.cut(timing["plant_s"], BUCKETS, labels=BUCKET_LABELS, include_lowest=True)
        buckets = (
            timing.assign(momento=b).groupby("momento", observed=True)["ganada"]
            .agg(rondas="size", win_pct=lambda s: 100 * s.mean()).reset_index()
        )

    summary = {
        "rondas_ataque": int(len(atk)),
        "rondas_con_plant": int(len(mine)),
        "plant_pct": 100 * len(mine) / len(atk) if len(atk) else float("nan"),
        "win_con_plant_pct": 100 * timing["ganada"].mean() if len(timing) else float("nan"),
        "plant_medio_s": timing["plant_s"].mean() if len(timing) else float("nan"),
        "plant_mediana_s": timing["plant_s"].median() if len(timing) else float("nan"),
        "post_plant_medio_ganadas_s": (
            timing[timing["ganada"]]["post_plant_s"].mean() if timing["ganada"].any() else float("nan")
        ),
        "rondas_defensa_con_plant_rival": int(dfn["planted"].sum()),
        "win_defensa_con_plant_pct": (
            100 * dfn[dfn["planted"]]["me_won"].mean() if dfn["planted"].any() else float("nan")
        ),
    }
    return {
        "attack": _site_table(atk),
        "defense": _site_table(dfn),
        "timing": timing.reset_index(drop=True),
        "buckets": buckets,
        "summary": summary,
    }
