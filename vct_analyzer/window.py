"""Ventana de análisis: los últimos N mapas jugados de CADA mapa (p. ej. los últimos 6 Ascent,
los últimos 6 Breeze…)."""
from __future__ import annotations

import pandas as pd

PER_MAP = 6


def last_per_map(games: pd.DataFrame, n: int = PER_MAP) -> pd.DataFrame:
    """Se queda con las n partidas más recientes de cada mapa."""
    if games.empty:
        return games
    g = games.sort_values(["played_at", "game_index"], ascending=[False, False], na_position="last")
    return g.groupby("map_name", sort=False).head(n).sort_values("played_at").copy()
