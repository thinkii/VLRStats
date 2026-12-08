"""Primeros duelos (primera baja de cada ronda) por zona y por jugador."""
from __future__ import annotations

from typing import Optional

import pandas as pd

from .dataset import TeamDataset

ZONE_COLS = ["zona", "primeras_bajas", "primeras_muertes", "duelos", "fk_pct", "rondas_ganadas_pct"]


def _first(ds: TeamDataset, player: Optional[str] = None, op_only: bool = False) -> pd.DataFrame:
    f = ds.kills[ds.kills["is_first"]]
    if op_only:  # duelos decididos con un Operator (lo use quien lo use)
        f = f[f["is_op"]]
    if player:
        f = f[(f["killer_is_me"] & (f["killer"] == player)) | (f["victim_is_me"] & (f["victim"] == player))]
    return f


def first_duels_by_zone(ds: TeamDataset, min_duels: int = 1, player: Optional[str] = None,
                       op_only: bool = False) -> pd.DataFrame:
    """Para cada zona (donde cae la víctima del primer duelo): bajas a favor, en contra,
    % de duelos ganados y % de rondas ganadas por el equipo tras ese duelo."""
    f = _first(ds, player, op_only)
    f = f[f["zone_v"] != ""]
    if f.empty:
        return pd.DataFrame(columns=ZONE_COLS)
    f = f.assign(
        fk=f["killer_is_me"].astype(int),
        fd=f["victim_is_me"].astype(int),
        won_after=f["me_won"].fillna(False).astype(bool),
    )
    g = f.groupby("zone_v").agg(
        primeras_bajas=("fk", "sum"), primeras_muertes=("fd", "sum"), duelos=("fk", "size"),
    )
    # % de rondas ganadas, separando según quién ganó el duelo
    g["fk_pct"] = 100 * g["primeras_bajas"] / g["duelos"]
    g["rondas_ganadas_pct"] = f.groupby("zone_v")["won_after"].mean() * 100
    g = g[g["duelos"] >= min_duels].sort_values("duelos", ascending=False)
    g.index.name = "zona"
    return g.reset_index()[ZONE_COLS]


def first_duels_by_player(ds: TeamDataset, player: Optional[str] = None,
                         op_only: bool = False) -> pd.DataFrame:
    f = _first(ds, player, op_only)
    fk = f[f["killer_is_me"]].groupby("killer").size().rename("primeras_bajas")
    fd = f[f["victim_is_me"]].groupby("victim").size().rename("primeras_muertes")
    t = pd.concat([fk, fd], axis=1).fillna(0).astype(int)
    if t.empty:
        return pd.DataFrame(columns=["jugador", "primeras_bajas", "primeras_muertes", "diferencia", "fk_pct"])
    t["diferencia"] = t["primeras_bajas"] - t["primeras_muertes"]
    t["fk_pct"] = 100 * t["primeras_bajas"] / (t["primeras_bajas"] + t["primeras_muertes"])
    t.index.name = "jugador"
    return t.sort_values("diferencia", ascending=False).reset_index()


def first_duel_overview(ds: TeamDataset, player: Optional[str] = None,
                        op_only: bool = False) -> dict[str, float]:
    f = _first(ds, player, op_only)
    n = len(f)
    out = {"rondas_con_duelo": n}
    if n:
        out["fk_pct"] = 100 * f["killer_is_me"].mean()
        out["win_tras_fk_pct"] = 100 * f[f["killer_is_me"]]["me_won"].fillna(False).astype(bool).mean() \
            if f["killer_is_me"].any() else float("nan")
        out["win_tras_fd_pct"] = 100 * f[f["victim_is_me"]]["me_won"].fillna(False).astype(bool).mean() \
            if f["victim_is_me"].any() else float("nan")
    return out
