"""Utilidades compartidas por los adaptadores."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from ..models import RoundRec


def iso_utc(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def ms_to_iso(ms: Optional[int]) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")


def fill_attackers(rounds: list[RoundRec], team1: str, team2: str) -> None:
    """Rellena `attacker` en rondas donde no se conoce, a partir de las que sí.

    Reglas: las rondas 1-12 comparten bando, las 13-24 son las del bando contrario y,
    en la prórroga (>24), el bando alterna cada ronda. Es una inferencia: las rondas
    con plant dan el dato directo y no se tocan.
    """
    def other(a: str) -> str:
        return team2 if a == team1 else team1

    def seg(n: int) -> int:
        return 0 if n <= 12 else 1 if n <= 24 else n

    known: dict[int, str] = {}
    for r in rounds:
        if r.attacker:
            known.setdefault(seg(r.round_num), r.attacker)
    if 0 in known and 1 not in known:
        known[1] = other(known[0])
    if 1 in known and 0 not in known:
        known[0] = other(known[1])
    for r in sorted(rounds, key=lambda x: x.round_num):
        s = seg(r.round_num)
        if r.attacker:
            known.setdefault(s, r.attacker)
            continue
        if s not in known and r.round_num > 25 and seg(r.round_num - 1) in known:
            known[s] = other(known[seg(r.round_num - 1)])
        if s in known:
            r.attacker = known[s]
