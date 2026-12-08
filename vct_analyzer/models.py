"""Modelo de datos común a todas las fuentes (VLR.gg, Riot, importación)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Optional

# Prioridad al resolver duplicados entre fuentes: gana la más completa.
SOURCE_PRIORITY = {"riot": 3, "import": 2, "vlr": 1, "demo": 0}


def normalize(name: str | None) -> str:
    """Clave comparable de un nombre de equipo/jugador (sin tildes, sin símbolos)."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", str(name))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-z]+", "", s.casefold())


@dataclass
class Team:
    id: Optional[int]
    name: str
    tag: str = ""
    aliases: list[str] = field(default_factory=list)
    vlr_team_id: Optional[int] = None
    riot_puuids: list[str] = field(default_factory=list)

    def name_keys(self) -> set[str]:
        keys = {normalize(self.name), normalize(self.tag)}
        keys.update(normalize(a) for a in self.aliases)
        if normalize(self.name).startswith("team"):
            keys.add(normalize(self.name)[4:])
        keys.discard("")
        return keys

    def matches(self, name: str | None) -> bool:
        return normalize(name) in self.name_keys()


@dataclass
class RoundRec:
    round_num: int
    winner: str = ""
    win_type: str = ""  # elimination | detonate | defuse | time | other
    attacker: Optional[str] = None  # nombre del equipo que ataca
    plant_site: Optional[str] = None  # "A", "B", "C"...
    plant_ms: Optional[int] = None  # ms desde el inicio de la ronda
    plant_x: Optional[float] = None
    plant_y: Optional[float] = None
    planter: Optional[str] = None
    defuse_ms: Optional[int] = None
    end_ms: Optional[int] = None


@dataclass
class KillRec:
    round_num: int
    time_ms: int
    killer: str
    victim: str
    killer_team: str = ""
    victim_team: str = ""
    killer_x: Optional[float] = None
    killer_y: Optional[float] = None
    victim_x: Optional[float] = None
    victim_y: Optional[float] = None
    weapon: str = ""
    killer_agent: str = ""
    victim_agent: str = ""


@dataclass
class PlayerStat:
    player: str
    team: str
    agent: str = ""
    rounds: int = 0
    kills: int = 0
    deaths: int = 0
    assists: int = 0
    score: Optional[int] = None  # puntuación de combate total (ACS = score / rounds)
    damage: Optional[int] = None
    kast: Optional[float] = None  # 0..100
    hs_pct: Optional[float] = None  # 0..100
    first_kills: Optional[int] = None
    first_deaths: Optional[int] = None


@dataclass
class GameRecord:
    """Un mapa jugado."""

    source: str
    ext_id: str
    map_name: str
    team1: str
    team2: str
    score1: int
    score2: int
    played_at: str = ""  # ISO 8601 en UTC
    match_ext_id: str = ""
    event: str = ""
    stage: str = ""
    game_index: int = 1
    # "riot": unidades de juego | "unit": coordenadas ya normalizadas del minimapa (0..1)
    coord_space: str = "riot"
    rounds: list[RoundRec] = field(default_factory=list)
    kills: list[KillRec] = field(default_factory=list)
    players: list[PlayerStat] = field(default_factory=list)

    @property
    def game_id(self) -> str:
        return f"{self.source}:{self.ext_id}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GameRecord":
        def pick(klass, obj):
            names = {f.name for f in fields(klass)}
            return klass(**{k: v for k, v in obj.items() if k in names})

        d = dict(d)
        rounds = [pick(RoundRec, r) for r in d.pop("rounds", []) or []]
        kills = [pick(KillRec, k) for k in d.pop("kills", []) or []]
        players = [pick(PlayerStat, p) for p in d.pop("players", []) or []]
        names = {f.name for f in fields(cls)}
        base = {k: v for k, v in d.items() if k in names}
        return cls(rounds=rounds, kills=kills, players=players, **base)


@dataclass
class MatchRef:
    """Referencia a un partido/serie descubierto en una fuente."""

    source: str
    ext_id: str
    played_at: str = ""
    label: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


VITALITY_PRESET = Team(
    id=None,
    name="Team Vitality",
    tag="VIT",
    aliases=["Vitality"],
    # ID de VLR.gg: compruébalo en vlr.gg/team/<id>. La sincronización avisa si no coincide.
    vlr_team_id=2059,
)
