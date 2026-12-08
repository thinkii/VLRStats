"""Hilos de trabajo: la red y la base de datos nunca bloquean la interfaz.

Cada hilo abre su propia conexión SQLite (las conexiones no se comparten entre hilos).
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..config import Settings, cache_dir, db_path
from ..db import Database
from ..maps import MapCatalog
from ..models import Team
from ..sync import SyncReport, build_sources, sync_team


class SyncThread(QThread):
    progress = Signal(str)
    done = Signal(object)  # SyncReport

    def __init__(self, team: Team, settings: Settings, full: bool = False, parent=None):
        super().__init__(parent)
        self.team, self.settings, self.full = team, settings, full
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        rep = SyncReport()
        try:
            db = Database(db_path())
            catalog = MapCatalog(cache_dir())
            if not catalog.maps:  # primera vez: minimapas, callouts y agentes
                self.progress.emit("Descargando datos de mapas (valorant-api.com)…")
                if not catalog.refresh():
                    self.progress.emit("  sin conexión a valorant-api.com: se usarán zonas aproximadas")
            rep = sync_team(db, self.team, build_sources(self.settings, catalog),
                            self.progress.emit, lambda: self._cancel, self.full)
            db.close()
        except Exception as e:  # noqa: BLE001
            rep.errors.append(f"{type(e).__name__}: {e}")
        self.done.emit(rep)
