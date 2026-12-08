"""Rutas de la aplicación y ajustes del usuario."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_NAME = "VCTAnalyzer"


def app_dir() -> Path:
    """Carpeta de datos de la app (en Windows: %APPDATA%/VCTAnalyzer).

    Se puede forzar otra ruta con la variable de entorno VCT_ANALYZER_HOME
    (útil para pruebas).
    """
    override = os.environ.get("VCT_ANALYZER_HOME")
    if override:
        p = Path(override)
    elif os.environ.get("APPDATA"):
        p = Path(os.environ["APPDATA"]) / APP_NAME
    else:
        p = Path.home() / f".{APP_NAME.lower()}"
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return app_dir() / "vct.db"


def cache_dir() -> Path:
    p = app_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Settings:
    riot_api_key: str = ""
    riot_region: str = "eu"  # ap, br, eu, kr, latam, na
    use_vlr: bool = True
    use_riot: bool = True
    auto_update: bool = True
    update_minutes: int = 15
    last_team: str = ""

    @staticmethod
    def _file() -> Path:
        return app_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            data = json.loads(cls._file().read_text(encoding="utf-8"))
            names = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k in names:
                    setattr(s, k, v)
        except (OSError, ValueError):
            pass
        return s

    def save(self) -> None:
        self._file().write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def effective_riot_key(self) -> str:
        """La variable de entorno RIOT_API_KEY tiene prioridad sobre el ajuste."""
        return os.environ.get("RIOT_API_KEY") or self.riot_api_key
