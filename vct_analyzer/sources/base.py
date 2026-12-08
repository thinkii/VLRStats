"""Interfaz común de las fuentes de datos."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Callable, Optional

from ..models import GameRecord, MatchRef, Team


class SourceUnavailable(Exception):
    """La fuente no se puede usar ahora (falta clave, librería, ID de equipo...)."""


class DataSource(ABC):
    name: str = ""
    label: str = ""

    @abstractmethod
    def check(self, team: Team) -> None:
        """Lanza SourceUnavailable (con un mensaje útil) si no se puede usar para este equipo."""

    @abstractmethod
    def discover(self, team: Team, since: Optional[datetime]) -> list[MatchRef]:
        """Partidos del equipo, opcionalmente solo los posteriores a `since`."""

    @abstractmethod
    def fetch(
        self, team: Team, ref: MatchRef, progress: Callable[[str], None] = lambda s: None
    ) -> list[GameRecord]:
        """Descarga y normaliza todos los mapas de un partido."""
