"""Importación de archivos JSON.

Formatos aceptados (.json o .jsonl, o una carpeta con varios):
  1. Formato propio: {"games": [...]}, una lista de juegos o un único juego
     (los campos son los de models.GameRecord).
  2. Respuesta cruda de la API de Riot (MatchDto de val-match-v1), sola o en lista.
     Para saber qué lado es tu equipo, el equipo debe tener PUUID configurados.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Iterator, Optional

from ..db import Database
from ..maps import MapCatalog
from ..models import GameRecord, Team
from .riot import parse_match


def _iter_objects(path: Path) -> Iterator[dict]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".jsonl":
        for line in text.splitlines():
            line = line.strip()
            if line:
                yield json.loads(line)
        return
    data = json.loads(text)
    if isinstance(data, dict) and "games" in data:
        data = data["games"]
    if isinstance(data, dict):
        yield data
    else:
        yield from data


def parse_object(obj: dict, team: Optional[Team], catalog: Optional[MapCatalog]) -> GameRecord:
    if "matchInfo" in obj and "roundResults" in obj:
        return parse_match(obj, team, catalog, source="import")
    g = GameRecord.from_dict(obj)
    g.source = "import"
    return g


def import_path(
    path: str | Path, db: Database, team: Optional[Team] = None,
    catalog: Optional[MapCatalog] = None, progress: Callable[[str], None] = lambda s: None,
) -> dict[str, int]:
    """Importa un archivo o carpeta. Devuelve contadores added/replaced/skipped/errors."""
    p = Path(path)
    files = sorted(p.rglob("*.json*")) if p.is_dir() else [p]
    counts = {"added": 0, "replaced": 0, "skipped": 0, "errors": 0}
    for f in files:
        try:
            for obj in _iter_objects(f):
                try:
                    g = parse_object(obj, team, catalog)
                    counts[db.add_game(g)] += 1
                except Exception as e:  # noqa: BLE001
                    counts["errors"] += 1
                    progress(f"  ⚠ {f.name}: {type(e).__name__}: {e}")
        except (OSError, ValueError) as e:
            counts["errors"] += 1
            progress(f"  ⚠ {f.name}: no se pudo leer ({e})")
    return counts
