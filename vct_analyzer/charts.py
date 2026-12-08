"""Gráficos (matplotlib, tema oscuro). Funciones puras sobre Figure, sin Qt.

Reglas de color (siempre iguales en toda la app):
  ataque = ROJO · defensa = AZUL · primeras bajas = AZUL · primeras muertes = ROJO.
Lo perdido / sin datos va en gris neutro. Los tamaños de letra se adaptan al tamaño
de la figura para que todo encaje en la ventana.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Optional

import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap, to_rgb
from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpec

from .analytics import (TeamDataset, density_grid, heatmap_points, map_pool, map_summary, plant_analysis,
                        team_summary)
from .analytics.heatmaps import HEATMAP_MODES

SURFACE = "#0f1724"
PANEL = "#152033"
INK = "#efefef"
INK2 = "#9aa7bd"
GRID = "#1e2a3f"
AXIS = "#34445f"
RED = "#e5484d"      # ataque · primeras muertes
BLUE = "#338ced"     # defensa · primeras bajas
GRAY = "#3b475c"     # perdidas / neutro
NEUTRAL = "#8b9bb4"  # métricas sin bando

ATK, DEF, FK, FD = RED, BLUE, BLUE, RED
MODE_COLOR = {"kills": BLUE, "deaths": RED, "first_kills": BLUE, "first_deaths": RED, "plants": RED,
              "op_kills": BLUE, "op_first_kills": BLUE, "op_deaths": RED, "op_first_deaths": RED,
              "op_deaths_by_rival": RED}


def short_name(ds: TeamDataset) -> str:
    n = ds.team.name or "El equipo"
    return n[5:] if n.lower().startswith("team ") else n


def heat_cmap(color: str) -> LinearSegmentedColormap:
    r, g, b = to_rgb(color)
    light = (min(1, r + 0.35), min(1, g + 0.35), min(1, b + 0.35))
    return LinearSegmentedColormap.from_list(
        "h", [(0.0, (r, g, b, 0.0)), (0.12, (r, g, b, 0.0)), (0.4, (r, g, b, 0.55)),
              (0.75, (r, g, b, 0.85)), (1.0, (*light, 0.95))])


# --------------------------------------------------------------------------- utilidades
class Sz:
    """Tamaños de letra según el tamaño de la figura."""

    def __init__(self, fig: Figure):
        w, h = fig.get_size_inches()
        k = float(np.clip(min(w / 11.0, h / 6.5), 0.62, 1.5))
        self.k = k
        self.title = 11.5 * k
        self.text = 9.5 * k
        self.small = 8.2 * k
        self.big = 21 * k
        self.kpi = 8.5 * k


def _fig(fig: Figure) -> Sz:
    fig.clear()
    fig.set_facecolor(SURFACE)
    return Sz(fig)


def _ax(fig, spec, title: str = "", sz: Optional[Sz] = None, grid: Optional[str] = None):
    ax = fig.add_subplot(spec)
    ax.set_facecolor(SURFACE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=sz.small if sz else 8, length=2.5)
    if grid:
        ax.grid(axis=grid, color=GRID, linewidth=0.7)
        ax.set_axisbelow(True)
    if title:
        ax.set_title(title, loc="left", color=INK, fontsize=sz.title if sz else 11, pad=8)
    return ax


def _message(fig: Figure, text: str, sz: Optional[Sz] = None) -> None:
    fig.clear()
    fig.set_facecolor(SURFACE)
    fig.text(0.5, 0.5, text, ha="center", va="center", color=INK2,
             fontsize=(sz.title if sz else 11), wrap=True)


def _no_data(ax, sz: Sz, text: str = "Sin datos") -> None:
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.text(0.5, 0.5, text, ha="center", va="center", color=INK2, fontsize=sz.text,
            transform=ax.transAxes)


def _pct(v, nd: int = 0) -> str:
    return "—" if v is None or not np.isfinite(v) else f"{v:.{nd}f}%"


def _kpis(fig: Figure, spec, items: list[tuple[str, str, str, str]], sz: Sz) -> None:
    """Fichas de cifras clave. items: (etiqueta, valor, detalle, color del acento)."""
    sub = spec.subgridspec(1, len(items), wspace=0.08)
    for i, (label, value, detail, color) in enumerate(items):
        ax = fig.add_subplot(sub[0, i])
        ax.set_facecolor({RED: CARD_RED, BLUE: CARD_BLUE}.get(color, PANEL))
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(False)
        ax.axhline(1, color=color, lw=3.2 * sz.k, xmin=0, xmax=1)
        ax.set_ylim(0, 1)
        ax.set_xlim(0, 1)
        ax.text(0.07, 0.80, label, color=INK2, fontsize=sz.kpi, va="center", transform=ax.transAxes)
        ax.text(0.07, 0.45, value, color=INK, fontsize=sz.big, fontweight="bold", va="center",
                transform=ax.transAxes)
        if detail:
            ax.text(0.07, 0.12, detail, color=INK2, fontsize=sz.small, va="center", transform=ax.transAxes)


def _stacked_pct(ax, table: pd.DataFrame, color: str, sz: Sz, won_label: str, show: str = "won") -> None:
    """Barras horizontales al 100%: ganadas (color del bando) / perdidas (gris) por sitio."""
    if table.empty:
        _no_data(ax, sz, "Sin rondas con esta información")
        return
    t = table.iloc[::-1].reset_index(drop=True)
    y = np.arange(len(t))
    won = t["win_pct"].to_numpy(float)
    if show == "lost":  # se destaca el % de rondas PERDIDAS
        won = 100 - won
    ax.barh(y, won, height=0.58, color=color, zorder=3, label=won_label)
    ax.barh(y, 100 - won, left=won, height=0.58, color=GRAY, zorder=3, label="Resto", linewidth=0)
    for yi, (w, n, g, rep) in enumerate(zip(won, t["rondas"], t["ganadas"], t["reparto_pct"])):
        if w >= 14:
            ax.text(2.5, yi, f"{w:.0f}%", va="center", ha="left", color="white",
                    fontsize=sz.text, fontweight="bold", zorder=4)
        else:
            ax.text(100 - 2.5, yi, f"{w:.0f}%", va="center", ha="right", color=INK,
                    fontsize=sz.text, fontweight="bold", zorder=4)
    ax.set_yticks(y)
    ax.set_yticks(y)
    ax.set_yticklabels(
        [f"Sitio {s}\n{(n - g) if show == 'lost' else g}/{n} rondas · {rep:.0f}%"
         for s, g, n, rep in zip(t["sitio"], t["ganadas"], t["rondas"], t["reparto_pct"])],
        color=INK, fontsize=sz.small, linespacing=1.4)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"])
    ax.set_ylim(-0.6, len(t) - 0.4)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)


# --------------------------------------------------------------------------- mapa de calor
@lru_cache(maxsize=32)
def _load_minimap(path: str) -> np.ndarray:
    """Minimapa ya reducido y en memoria: abrirlo del disco en cada dibujo era lo más lento."""
    from PIL import Image

    im = Image.open(path).convert("RGBA")
    if max(im.size) > 520:
        k = 520 / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    return np.asarray(im)


def _minimap(ax, ds: TeamDataset, map_name: str, sz: Sz) -> None:
    info = ds.catalog.get(map_name) if ds.catalog else None
    ax.set_facecolor(SURFACE)
    if info is not None and info.image_path:
        ax.imshow(_load_minimap(info.image_path), extent=(0, 1, 1, 0), zorder=0, interpolation="nearest")
    else:
        for i in range(1, 4):
            ax.axhline(i / 4, color=GRID, lw=0.8, zorder=0)
            ax.axvline(i / 4, color=GRID, lw=0.8, zorder=0)
    ax.set_xlim(0, 1)
    ax.set_ylim(1, 0)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_color(AXIS)


def _heat_layer(ax, pts: pd.DataFrame, color: str, always_points: bool = True, size: float = 1.0) -> None:
    if not len(pts):
        return
    ax.imshow(density_grid(pts), extent=(0, 1, 1, 0), cmap=heat_cmap(color), vmin=0, vmax=1,
              interpolation="bilinear", zorder=2, alpha=0.7)
    if always_points:
        ax.scatter(pts["u"], pts["v"], s=34 * size, color=color, edgecolor="white", linewidth=1.0,
                   zorder=3)


def draw_heatmap(fig: Figure, ds: TeamDataset, map_name: Optional[str], mode: str,
                 player: Optional[str] = None, side_label: str = "Ambos bandos") -> int:
    """Un mapa grande, o todos en cuadrícula. Siempre dibuja un punto por evento, en su
    posición exacta, con una nube de densidad suave detrás."""
    sz = _fig(fig)
    color = MODE_COLOR[mode]
    if ds.empty:
        _message(fig, "Sin partidos en la ventana de análisis.", sz)
        return 0
    if mode == "plants":
        player = None  # el plant no se filtra por jugador
    maps = [map_name] if map_name else ds.maps()
    total = 0
    n = len(maps)
    cols = 1 if n == 1 else min(4, int(np.ceil(np.sqrt(n * fig.get_figwidth() / fig.get_figheight()))))
    rows = int(np.ceil(n / cols))
    gs = GridSpec(rows, cols, figure=fig, left=0.02, right=0.98, bottom=0.03,
                  top=0.92 if n == 1 else 0.93, wspace=0.05, hspace=0.18)
    for i, m in enumerate(maps):
        ax = fig.add_subplot(gs[i // cols, i % cols])
        _minimap(ax, ds, m, sz)
        pts = heatmap_points(ds.filter(map_name=m), mode, player)
        total += len(pts)
        _heat_layer(ax, pts, color, always_points=True, size=sz.k)
        if not len(pts):
            ax.text(0.5, 0.5, "Sin datos", ha="center", va="center", color=INK2,
                    fontsize=sz.text, transform=ax.transAxes, zorder=4)
        ax.set_title(f"{m}  ·  n={len(pts)}", loc="left", color=INK, fontsize=sz.title, pad=5)
    who = f" · {player}" if player else ""
    fig.suptitle(f"{HEATMAP_MODES[mode]}{who} · {side_label}", x=0.02, ha="left", y=0.995,
                 color=INK, fontsize=sz.title)
    return total


# --------------------------------------------------------------------------- resumen
def draw_overview(fig: Figure, ds: TeamDataset) -> None:
    sz = _fig(fig)
    if ds.empty:
        _message(fig, "Aún no hay partidos en la ventana de análisis.\nPulsa «Actualizar».", sz)
        return
    s = team_summary(ds)
    gs = GridSpec(2, 1, figure=fig, height_ratios=[0.22, 0.78], left=0.04, right=0.98,
                  top=0.97, bottom=0.07, hspace=0.28)
    _kpis(fig, gs[0], [
        ("MAPAS", f"{s['mapas_ganados']}-{s['mapas'] - s['mapas_ganados']}", _pct(s["win_mapa_pct"]) + " ganados", INK2),
        ("RONDAS GANADAS", _pct(s["win_ronda_pct"]), f"{s['rondas']} rondas", INK2),
        ("ATAQUE", _pct(s["win_ataque_pct"]), "rondas ganadas", ATK),
        ("DEFENSA", _pct(s["win_defensa_pct"]), "rondas ganadas", DEF),
        ("PISTOLAS", _pct(s["win_pistol_pct"]), "rondas 1 y 13", INK2),
        ("PRIMERAS BAJAS", _pct(s.get("fk_pct")), f"gana tras FK {_pct(s.get('win_tras_fk_pct'))}", FK),
    ], sz)
    bottom = gs[1].subgridspec(1, 2, width_ratios=[0.56, 0.44], wspace=0.14)

    mp = map_pool(ds)
    ax = _ax(fig, bottom[0, 0], "Victorias de ronda por mapa y bando", sz, grid="y")
    x = np.arange(len(mp))
    w = 0.36
    ax.bar(x - w / 2 - 0.01, mp["atk_win_pct"], w, color=ATK, label="Ataque", zorder=3)
    ax.bar(x + w / 2 + 0.01, mp["def_win_pct"], w, color=DEF, label="Defensa", zorder=3)
    for xi, (a, d) in enumerate(zip(mp["atk_win_pct"], mp["def_win_pct"])):
        for off, v in ((-w / 2 - 0.01, a), (w / 2 + 0.01, d)):
            if np.isfinite(v):
                ax.text(xi + off, v + 1.5, f"{v:.0f}", ha="center", va="bottom", color=INK, fontsize=sz.small)
    ax.axhline(50, color=AXIS, lw=1, zorder=1)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{m}\n{g}/{j}" for m, g, j in zip(mp["mapa"], mp["ganados"], mp["jugados"])],
                       fontsize=sz.small, color=INK)
    ax.set_ylim(0, 112)
    ax.set_ylabel("% rondas ganadas", color=INK2, fontsize=sz.small)
    leg = ax.legend(frameon=False, fontsize=sz.small, loc="upper right", ncol=2)
    for t in leg.get_texts():
        t.set_color(INK2)

    ax2 = _ax(fig, bottom[0, 1], "Últimos mapas", sz)
    ax2.axis("off")
    g = ds.games.sort_values("played_at", ascending=False)
    rows = int(max(4, min(len(g), (fig.get_figheight() * 0.62) / (0.27 * sz.k))))
    g = g.head(rows)
    for i, (_, r) in enumerate(g.iterrows()):
        y = 1 - (i + 0.5) / max(rows, 1)
        col = DEF if r["won"] else RED
        ax2.add_patch(__import__("matplotlib.patches", fromlist=["Rectangle"]).Rectangle(
            (0, y - 0.35 / rows), 0.012, 0.7 / rows, color=col, transform=ax2.transAxes))
        ax2.text(0.04, y, f"{r['opp']}", color=INK, fontsize=sz.text, va="center", transform=ax2.transAxes)
        ax2.text(0.62, y, r["map_name"], color=INK2, fontsize=sz.text, va="center", transform=ax2.transAxes)
        ax2.text(1.0, y, f"{r['me_score']}-{r['opp_score']}", color=INK, fontsize=sz.text, va="center",
                 ha="right", fontweight="bold", transform=ax2.transAxes)
    ax2.set_ylim(0, 1)


# --------------------------------------------------------------------------- plants
def _mmss(sec: float) -> str:
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


AMBER = "#d9a441"   # solo para marcar «mejor»
CARD_RED = "#2b1b24"
CARD_BLUE = "#14253f"


def _site_columns(ax, table: pd.DataFrame, color: str, sz: Sz, lost: bool, best_is_high: bool) -> None:
    """Columnas grandes por sitio con el % y «x de y rondas». Marca el mejor y el peor sitio."""
    if table.empty:
        _no_data(ax, sz, "Sin rondas con plant")
        return
    t = table.reset_index(drop=True)
    n, g = t["rondas"].to_numpy(float), t["ganadas"].to_numpy(float)
    pct = 100 * ((n - g) if lost else g) / n
    cnt = (n - g) if lost else g
    x = np.arange(len(t))
    ax.bar(x, np.full(len(t), 100.0), 0.62, color=GRAY, zorder=2, alpha=0.55)
    ax.bar(x, pct, 0.62, color=color, zorder=3)
    for xi, (pc, c, nn) in enumerate(zip(pct, cnt, n)):
        ax.text(xi, max(pc, 14) / 2 + (0 if pc >= 14 else 0), f"{pc:.0f}%", ha="center", va="center",
                color="white", fontsize=sz.big * 1.25, fontweight="bold", zorder=5)
        ax.text(xi, -7, f"{int(c)} de {int(nn)} rondas {'perdidas' if lost else 'ganadas'}", ha="center", va="top", color=INK, fontsize=sz.text)
    ax.set_xticks(x)
    ax.set_xticklabels([f"SITIO {x_}" for x_ in t["sitio"]], color=INK, fontsize=sz.title,
                       fontweight="bold")
    ax.tick_params(axis="x", length=0, pad=34 * sz.k)
    ax.set_ylim(0, 108)
    ax.set_xlim(-0.6, len(t) - 0.4)
    ax.set_yticks([0, 50, 100])
    ax.set_yticklabels(["0%", "50%", "100%"])
    ax.spines["bottom"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)


def draw_plants(fig: Figure, ds: TeamDataset) -> None:
    sz = _fig(fig)
    pa = plant_analysis(ds)
    if pa["attack"].empty and pa["defense"].empty:
        _message(fig, "Sin rondas con plant en esta selección.", sz)
        return
    team = short_name(ds)
    gs = GridSpec(1, 2, figure=fig, left=0.06, right=0.98, top=0.82, bottom=0.2, wspace=0.18)
    for i, (key, title, color, card, lost, hi, sub) in enumerate((
            ("attack", f"{team} gana la ronda según plante en:", ATK, CARD_RED, False, True,
             "Ataque · % de rondas ganadas según el sitio donde planta"),
            ("defense", f"{team} pierde la ronda si el rival planta en:", DEF, CARD_BLUE, True, False,
             "Defensa · % de rondas perdidas según el sitio donde planta el rival"))):
        ax = _ax(fig, gs[0, i], "", sz)
        ax.set_facecolor(card)
        _site_columns(ax, pa[key], color, sz, lost, hi)
        ax.set_title(title, loc="left", color=INK, fontsize=sz.title * 1.15, fontweight="bold", pad=26 * sz.k)
        ax.text(0, 1.035, sub, transform=ax.transAxes, color=INK2, fontsize=sz.small, va="bottom")


# --------------------------------------------------------------------------- un mapa
def draw_map_summary(fig: Figure, ds: TeamDataset, map_name: str) -> None:
    sz = _fig(fig)
    sm = map_summary(ds, map_name)
    if not sm:
        _message(fig, f"Sin partidos de {map_name} en la ventana de análisis.", sz)
        return
    sub = ds.filter(map_name=map_name)
    gs = GridSpec(2, 2, figure=fig, height_ratios=[0.2, 0.8], width_ratios=[0.42, 0.58],
                  left=0.03, right=0.98, top=0.96, bottom=0.05, wspace=0.12, hspace=0.12)
    _kpis(fig, gs[0, :], [
        ("PARTIDAS", f"{sm['ganados']}-{sm['jugados'] - sm['ganados']}", _pct(sm["win_pct"]) + " ganadas", INK2),
        ("RONDAS", _pct(sm["win_ronda_pct"]), "ganadas", INK2),
        ("ATAQUE", _pct(sm["win_ataque_pct"]), f"{sm['atk_won']} de {sm['atk_n']} rondas", ATK),
        ("DEFENSA", _pct(sm["win_defensa_pct"]), f"{sm['def_won']} de {sm['def_n']} rondas", DEF),
        ("PRIMERAS BAJAS", _pct(sm["fk_pct"]), "de los primeros duelos", FK),
    ], sz)
    ax = fig.add_subplot(gs[1, 0])
    _minimap(ax, ds, map_name, sz)
    _heat_layer(ax, heatmap_points(sub, "plants"), ATK, always_points=True, size=sz.k)
    ax.set_title("Dónde planto la bomba (ataque)", loc="left", color=INK, fontsize=sz.title, pad=6)

    right = gs[1, 1].subgridspec(2, 1, height_ratios=[0.5, 0.5], hspace=0.6)
    pa = plant_analysis(sub)
    ax = _ax(fig, right[0], f"{short_name(ds)} gana la ronda según plante en:", sz, grid="x")
    _stacked_pct(ax, pa["attack"], ATK, sz, "Ganadas")
    ax = _ax(fig, right[1], f"{short_name(ds)} pierde la ronda si el rival planta en:", sz, grid="x")
    _stacked_pct(ax, pa["defense"], DEF, sz, "Perdidas", show="lost")
