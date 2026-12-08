"""Metadatos de mapas, calibración de coordenadas y zonas (callouts).

Los datos de calibración, callouts y minimapas se descargan de valorant-api.com
(comunidad, no oficial de Riot) y se guardan en caché. Sin conexión la app sigue
funcionando con una aproximación: normaliza las coordenadas con los límites de los
propios datos y divide el mapa en una cuadrícula 4x4.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from .models import normalize

try:  # scipy es opcional en tiempo de importación
    from scipy.spatial import cKDTree
except Exception:  # pragma: no cover
    cKDTree = None

API_MAPS = "https://valorant-api.com/v1/maps"
API_AGENTS = "https://valorant-api.com/v1/agents?isPlayableCharacter=true"

# Nombres internos de los mapas en los datos de Riot.
CODENAMES = {
    "ascent": "Ascent", "bonsai": "Split", "triad": "Haven", "duality": "Bind",
    "port": "Icebox", "foxtrot": "Breeze", "canyon": "Fracture", "pitt": "Pearl",
    "jam": "Lotus", "juliett": "Sunset", "infinity": "Abyss", "rook": "Corrode",
}


@dataclass
class Callout:
    region: str
    super_region: str
    x: float
    y: float


@dataclass
class MapInfo:
    name: str
    map_url: str = ""
    x_mult: float = 0.0
    y_mult: float = 0.0
    x_add: float = 0.0
    y_add: float = 0.0
    callouts: list[Callout] = field(default_factory=list)
    image_path: Optional[str] = None

    @property
    def calibrated(self) -> bool:
        return self.x_mult != 0 and self.y_mult != 0


# Las 8 simetrías del cuadrado: pasan de (u, v) de los datos a (u, v) del minimapa mostrado.
ORIENT_FUNCS = [
    lambda u, v: (u, v),            # 0 sin cambios
    lambda u, v: (1 - v, u),        # 1 girar 90° a la derecha
    lambda u, v: (1 - u, 1 - v),    # 2 girar 180°
    lambda u, v: (v, 1 - u),        # 3 girar 90° a la izquierda
    lambda u, v: (1 - u, v),        # 4 reflejar horizontalmente
    lambda u, v: (u, 1 - v),        # 5 reflejar verticalmente
    lambda u, v: (v, u),            # 6 transponer
    lambda u, v: (1 - v, 1 - u),    # 7 transponer inversa
]
ORIENT_LABELS = [
    "sin cambios", "girar 90° a la derecha", "girar 180°", "girar 90° a la izquierda",
    "reflejar horizontalmente", "reflejar verticalmente", "transponer", "transponer inversa",
]
_REFLECTION_PENALTY = 0.003  # a igualdad de ajuste se prefiere un giro a un reflejo


def site_reference(info: "MapInfo") -> dict[str, tuple[float, float]]:
    """Posición (u, v) en el minimapa de cada sitio (A, B, C), según los callouts 'X Site'."""
    ref: dict[str, list[tuple[float, float]]] = {}
    if info is None or not info.calibrated:
        return {}
    for c in info.callouts:
        m = re.match(r"^\s*([A-C])\s*site\s*$", c.region or "", re.IGNORECASE)
        if m:
            ref.setdefault(m.group(1).upper(), []).append(
                (c.y * info.x_mult + info.x_add, c.x * info.y_mult + info.y_add))
    return {k: (float(np.mean([p[0] for p in v])), float(np.mean([p[1] for p in v])))
            for k, v in ref.items()}


def detect_orientation(info: Optional["MapInfo"], plants) -> tuple[int, str, Optional[float]]:
    """Averigua qué simetría hay que aplicar a las coordenadas (u, v) de los datos para que
    los plants caigan sobre los sitios del minimapa. `plants`: DataFrame con site, x, y.

    Devuelve (índice, estado, error). Estado: auto | sin datos | sin referencia | sin ajuste fiable.
    """
    ref = site_reference(info)
    if not ref:
        return 0, "sin referencia", None
    cents: dict[str, tuple[float, float]] = {}
    for site, g in plants.groupby("site"):
        site = str(site).upper()
        if site in ref and len(g) >= 3:
            cents[site] = (float(g["x"].median()), float(g["y"].median()))
    if len(cents) < 2:
        return 0, "sin datos", None
    errs = []
    for i, f in enumerate(ORIENT_FUNCS):
        e = float(np.mean([
            (f(*cents[k])[0] - ref[k][0]) ** 2 + (f(*cents[k])[1] - ref[k][1]) ** 2 for k in cents
        ]))
        errs.append(e + (_REFLECTION_PENALTY if i >= 4 else 0.0))
    best = int(np.argmin(errs))
    if errs[best] > 0.03:
        return 0, "sin ajuste fiable", float(errs[best])
    return best, "auto", float(errs[best])


def mask_orientation(info: Optional["MapInfo"], uv: np.ndarray) -> tuple[int, str, Optional[float]]:
    """Respaldo: elige la simetría que deja más puntos (u, v) sobre la parte dibujada
    (opaca) del minimapa. Solo es fiable si gana por margen claro."""
    if info is None or not info.image_path or len(uv) < 20:
        return 0, "sin datos", None
    try:
        from PIL import Image

        a = np.asarray(Image.open(info.image_path).convert("RGBA").resize((128, 128)))[..., 3] > 20
    except Exception:  # noqa: BLE001
        return 0, "sin datos", None
    uv = uv[np.isfinite(uv).all(axis=1)]
    if len(uv) < 20:
        return 0, "sin datos", None
    scores = []
    for i, f in enumerate(ORIENT_FUNCS):
        u, v = f(uv[:, 0], uv[:, 1])
        ix = np.clip((np.asarray(u) * 127).round().astype(int), 0, 127)
        iy = np.clip((np.asarray(v) * 127).round().astype(int), 0, 127)
        scores.append(float(a[iy, ix].mean()) - (_REFLECTION_PENALTY if i >= 4 else 0.0))
    order = np.argsort(scores)[::-1]
    best, second = int(order[0]), int(order[1])
    if scores[best] - scores[second] < 0.03:
        return 0, "sin ajuste fiable", scores[best]
    return best, "máscara", scores[best]


class MapCatalog:
    def __init__(self, cache_dir: Optional[Path] = None):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.maps: dict[str, MapInfo] = {}
        self.agents: dict[str, str] = {}
        self._load_cache()

    # --------------------------------------------------------------- caché
    def _load_cache(self) -> None:
        if not self.cache_dir:
            return
        mp = self.cache_dir / "maps.json"
        ag = self.cache_dir / "agents.json"
        try:
            if mp.exists():
                self._ingest_maps(json.loads(mp.read_text(encoding="utf-8")))
            if ag.exists():
                self.agents = json.loads(ag.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass

    def _ingest_maps(self, data: list[dict]) -> None:
        for m in data:
            name = m.get("displayName")
            if not name:
                continue
            info = MapInfo(
                name=name,
                map_url=m.get("mapUrl") or "",
                x_mult=float(m.get("xMultiplier") or 0),
                y_mult=float(m.get("yMultiplier") or 0),
                x_add=float(m.get("xScalarToAdd") or 0),
                y_add=float(m.get("yScalarToAdd") or 0),
                callouts=[
                    Callout(
                        c.get("regionName", ""), c.get("superRegionName", ""),
                        float(c["location"]["x"]), float(c["location"]["y"]),
                    )
                    for c in (m.get("callouts") or [])
                    if c.get("location")
                ],
            )
            if self.cache_dir:
                img = self.cache_dir / f"minimap_{normalize(name)}.png"
                if img.exists():
                    info.image_path = str(img)
            self.maps[normalize(name)] = info

    def refresh(self, timeout: float = 15.0) -> bool:
        """Descarga mapas, agentes y minimapas. Devuelve False si no hay conexión."""
        try:
            import requests

            r = requests.get(API_MAPS, timeout=timeout)
            r.raise_for_status()
            data = r.json()["data"]
            if self.cache_dir:
                (self.cache_dir / "maps.json").write_text(json.dumps(data), encoding="utf-8")
            self._ingest_maps(data)
            for m in data:
                self._download_image(m, timeout)
            a = requests.get(API_AGENTS, timeout=timeout)
            a.raise_for_status()
            self.agents = {x["uuid"].lower(): x["displayName"] for x in a.json()["data"]}
            if self.cache_dir:
                (self.cache_dir / "agents.json").write_text(
                    json.dumps(self.agents), encoding="utf-8"
                )
            return True
        except Exception:
            return False

    def _download_image(self, m: dict, timeout: float) -> None:
        if not self.cache_dir or not m.get("displayIcon") or not m.get("displayName"):
            return
        dest = self.cache_dir / f"minimap_{normalize(m['displayName'])}.png"
        if not dest.exists():
            try:
                import requests

                img = requests.get(m["displayIcon"], timeout=timeout)
                img.raise_for_status()
                dest.write_bytes(img.content)
            except Exception:
                return
        info = self.maps.get(normalize(m["displayName"]))
        if info:
            info.image_path = str(dest)

    # --------------------------------------------------------------- consultas
    def register(self, info: MapInfo) -> None:
        self.maps[normalize(info.name)] = info

    def get(self, name: str) -> Optional[MapInfo]:
        return self.maps.get(normalize(self.resolve_name(name)))

    def resolve_name(self, raw: str) -> str:
        """Convierte '/Game/Maps/Bonsai/Bonsai' o 'Bonsai' en 'Split'."""
        if not raw:
            return ""
        for info in self.maps.values():
            if info.map_url and info.map_url == raw:
                return info.name
        last = raw.rstrip("/").split("/")[-1]
        return CODENAMES.get(last.casefold(), last)

    def agent_name(self, uuid: str) -> str:
        return self.agents.get((uuid or "").lower(), uuid or "")


class MapGeometry:
    """Convierte coordenadas de un mapa a minimapa (u, v en 0..1) y a zonas."""

    GRID = 4

    def __init__(self, info: Optional[MapInfo], sample_xy: Optional[np.ndarray] = None,
                 orient: int = 0):
        self.info = info
        self.orient = orient if 0 <= orient < len(ORIENT_FUNCS) else 0
        self.bounds: Optional[tuple[float, float, float, float]] = None
        self._tree = None
        self._labels: dict[str, list[str]] = {"region": [], "super": []}
        if info is not None and info.calibrated and info.callouts and cKDTree is not None:
            pts = np.array([[c.x, c.y] for c in info.callouts], dtype=float)
            self._tree = cKDTree(pts)
            self._labels["region"] = [c.region for c in info.callouts]
            self._labels["super"] = [c.super_region or c.region for c in info.callouts]
        if (info is None or not info.calibrated) and sample_xy is not None and len(sample_xy):
            xy = sample_xy[np.isfinite(sample_xy).all(axis=1)]
            if len(xy) >= 2:
                lo = np.percentile(xy, 1, axis=0)
                hi = np.percentile(xy, 99, axis=0)
                self.bounds = (lo[0], hi[0], lo[1], hi[1])

    @property
    def calibrated(self) -> bool:
        return self.info is not None and self.info.calibrated

    def to_uv(self, x, y, space: str):
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        if space == "unit":
            return ORIENT_FUNCS[self.orient](x, y)
        if self.calibrated:
            i = self.info
            return y * i.x_mult + i.x_add, x * i.y_mult + i.y_add
        if self.bounds is not None:
            x0, x1, y0, y1 = self.bounds
            u = (y - y0) / max(y1 - y0, 1e-9)
            v = 1.0 - (x - x0) / max(x1 - x0, 1e-9)
            return u, v
        return np.full_like(x, np.nan), np.full_like(y, np.nan)

    def to_units(self, x, y, space: str):
        """Coordenadas de juego (unidades Riot) o None si no es posible."""
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        if space == "riot":
            return x, y
        if self.calibrated:
            i = self.info
            if space == "unit":  # primero la orientación, luego la inversa de la calibración
                x, y = ORIENT_FUNCS[self.orient](x, y)
            return (y - i.y_add) / i.y_mult, (x - i.x_add) / i.x_mult
        return None

    def zones(self, x, y, space: str, level: str = "region") -> np.ndarray:
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        out = np.full(len(x), "", dtype=object)
        ok = np.isfinite(x) & np.isfinite(y)
        if not ok.any():
            return out
        units = self.to_units(x, y, space) if self._tree is not None else None
        if units is not None:
            ux, uy = units
            _, idx = self._tree.query(np.column_stack([ux[ok], uy[ok]]))
            labels = self._labels["super" if level == "super" else "region"]
            out[ok] = [labels[i] for i in idx]
            return out
        u, v = self.to_uv(x, y, space)
        good = ok & np.isfinite(u) & np.isfinite(v)
        n = self.GRID
        col = np.clip((u[good] * n).astype(int), 0, n - 1)
        row = np.clip((v[good] * n).astype(int), 0, n - 1)
        out[good] = [f"Zona {chr(65 + r)}{c + 1}" for r, c in zip(row, col)]
        return out
