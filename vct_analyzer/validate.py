"""Comprobaciones de coherencia de un mapa descargado. No corrigen nada: avisan.

Cada una compara dos datos que deben decir lo mismo (marcador y rondas, bando y tipo de
victoria, plant y atacante). Si fallan, algún dato de la fuente se está leyendo mal.
"""
from __future__ import annotations


def validate_game(rounds, tn, score1, score2, planter_team=None) -> list[str]:
    t1, t2 = tn
    out: list[str] = []
    n = len(rounds)
    w1 = sum(1 for r in rounds if r.winner == t1)
    w2 = sum(1 for r in rounds if r.winner == t2)
    if n != int(score1 or 0) + int(score2 or 0):
        out.append(f"hay {n} rondas pero el marcador {score1}-{score2} suma {int(score1 or 0) + int(score2 or 0)}")
    if (w1, w2) != (int(score1 or 0), int(score2 or 0)):
        out.append(f"las rondas ganadas ({w1}-{w2}) no coinciden con el marcador {score1}-{score2}")
    no_att = [r.round_num for r in rounds if not r.attacker]
    if no_att:
        out.append(f"{len(no_att)} rondas sin bando conocido")
    bad_type = []
    for r in rounds:
        planted = bool(r.plant_site)
        if r.win_type == "detonate" and not (planted and r.attacker and r.winner == r.attacker):
            bad_type.append(r.round_num)
        if r.win_type == "defuse" and not (planted and r.attacker and r.winner != r.attacker):
            bad_type.append(r.round_num)
    if bad_type:
        out.append(f"el tipo de victoria no cuadra con el bando/plant en las rondas {bad_type[:8]}")
    # Estructura de bandos: 1-12 un equipo ataca, 13-24 el otro, y en prórroga se alterna
    first = {r.attacker for r in rounds if r.attacker and r.round_num <= 12}
    second = {r.attacker for r in rounds if r.attacker and 13 <= r.round_num <= 24}
    if len(first) > 1 or len(second) > 1 or (first and second and first == second):
        out.append("los bandos no siguen la estructura 12 + 12 rondas")
    return out
