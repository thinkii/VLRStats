"""Mapas de calor: puntos y densidad (el dibujo está en charts.py)."""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter

from .dataset import TeamDataset

HEATMAP_MODES = {
    "kills": "Bajas conseguidas (posición del que mata)",
    "deaths": "Muertes (posición de la baja)",
    "first_kills": "Primeras bajas conseguidas",
    "first_deaths": "Primeras muertes",
    "plants": "Plants (cuando ataca)",
    "op_kills": "Bajas con Operator (posición del que mata)",
    "op_first_kills": "Primeras bajas con Operator",
    "op_deaths": "Muertes de jugadores que mataron con Operator esa ronda",
    "op_first_deaths": "Primeras muertes de jugadores que mataron con Operator esa ronda",
    "op_deaths_by_rival": "Muertes causadas por un Operator rival",
}
UI_MODES = ["kills", "deaths", "first_kills", "first_deaths", "op_kills", "op_first_kills"]
OP_MODES = {"op_kills", "op_first_kills", "op_deaths", "op_first_deaths", "op_deaths_by_rival"}
KILL_MODES = {"kills", "first_kills", "op_kills", "op_first_kills"}
DEATH_MODES = {"deaths", "first_deaths", "op_deaths", "op_first_deaths", "op_deaths_by_rival"}


def heatmap_points(ds: TeamDataset, mode: str, player: Optional[str] = None) -> pd.DataFrame:
    """Puntos (u, v en 0..1 del minimapa) para el modo pedido. Columnas: u, v, player."""
    if mode == "plants":
        r = ds.rounds[(ds.rounds["me_side"] == "atk") & ds.rounds["planted"]]
        if player:
            r = r[r["planter"] == player]
        out = pd.DataFrame({"u": r["pu"], "v": r["pv"], "player": r["planter"]})
    else:
        k = ds.kills
        if mode in KILL_MODES:
            k = k[k["killer_is_me"]]
            if mode.endswith("first_kills"):
                k = k[k["is_first"]]
            if mode.startswith("op_"):
                k = k[k["is_op"]]
            out = pd.DataFrame({"u": k["ku"], "v": k["kv"], "player": k["killer"]})
        elif mode in DEATH_MODES:
            k = k[k["victim_is_me"]]
            if mode.endswith("first_deaths"):
                k = k[k["is_first"]]
            if mode in ("op_deaths", "op_first_deaths"):
                k = k[k["op_user_round"]]
            elif mode == "op_deaths_by_rival":
                k = k[k["is_op"]]
            out = pd.DataFrame({"u": k["vu"], "v": k["vv"], "player": k["victim"]})
        else:
            raise ValueError(f"modo desconocido: {mode}")
        if player:
            out = out[out["player"] == player]
    out = out.dropna(subset=["u", "v"])
    return out[(out["u"].between(-0.05, 1.05)) & (out["v"].between(-0.05, 1.05))]


def density_grid(points: pd.DataFrame, bins: int = 96, sigma: float = 2.2) -> np.ndarray:
    """Matriz [v, u] con la densidad suavizada, normalizada a 0..1 (0 si no hay datos)."""
    if points.empty:
        return np.zeros((bins, bins))
    h, _, _ = np.histogram2d(
        points["v"].to_numpy(), points["u"].to_numpy(),
        bins=bins, range=[[0, 1], [0, 1]],
    )
    h = gaussian_filter(h, sigma=sigma)
    m = h.max()
    return h / m if m > 0 else h
