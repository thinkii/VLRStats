"""Verificación independiente: se generan partidos al azar con la verdad conocida (calculada
con bucles simples, sin pandas) y se comprueba que el análisis de la app da lo mismo."""
import os
import random
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vct_analyzer.analytics import build_dataset, heatmap_points, plant_analysis  # noqa: E402
from vct_analyzer.db import Database  # noqa: E402
from vct_analyzer.models import GameRecord, KillRec, PlayerStat, RoundRec, Team  # noqa: E402
from vct_analyzer.validate import validate_game  # noqa: E402

ME, OPP = "Team Vitality", "Rival"
MAPS = ["Ascent", "Pearl", "Haven"]


def make_game(rng: random.Random, i: int):
    first_atk = rng.choice([ME, OPP])
    other = OPP if first_atk == ME else ME
    score = {ME: 0, OPP: 0}
    rounds, kills = [], []
    n = 0
    while True:
        n += 1
        att = first_atk if n <= 12 else other if n <= 24 else (other if (n - 25) % 2 == 0 else first_atk)
        dfn = OPP if att == ME else ME
        planted = rng.random() < 0.7
        site = rng.choice("ABC") if planted else None
        att_wins = rng.random() < (0.55 if planted else 0.3)
        winner = att if att_wins else dfn
        wt = ("detonate" if att_wins else "defuse") if planted else "elimination"
        r = RoundRec(n, winner, wt, att, site, 40_000 if planted else None,
                     0.3 if planted else None, 0.4 if planted else None, "p" if planted else None,
                     defuse_ms=80_000 if planted and not att_wins else None)
        rounds.append(r)
        for k in range(rng.randint(1, 4)):
            ks = rng.choice([ME, OPP])
            vs = OPP if ks == ME else ME
            kills.append(KillRec(n, 5_000 + 4_000 * k, f"{ks[:1]}k{k}", f"{vs[:1]}v{k}", ks, vs,
                                 rng.random(), rng.random(), rng.random(), rng.random()))
        score[winner] += 1
        a, b = score[ME], score[OPP]
        if (a >= 13 or b >= 13) and abs(a - b) >= 2:
            break
        if n > 40:
            break
    g = GameRecord(
        source="vlr", ext_id=f"{i}-1", match_ext_id=str(i), map_name=rng.choice(MAPS), team1=ME, team2=OPP,
        score1=score[ME], score2=score[OPP], coord_space="unit",
        played_at=(datetime(2026, 5, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat(),
        rounds=rounds, kills=kills, players=[PlayerStat("pk", ME, rounds=n)],
    )
    return g


@pytest.mark.parametrize("seed", range(12))
def test_analysis_matches_bruteforce(tmp_path, seed):
    rng = random.Random(seed)
    db = Database(tmp_path / "o.db")
    team = Team(None, ME, "VIT", ["Vitality"], 2059)
    team.id = db.save_team(team)
    games = [make_game(rng, i) for i in range(20)]
    for g in games:
        assert validate_game(g.rounds, (ME, OPP), g.score1, g.score2) == []  # el generador es coherente
        db.add_game(g)
    # Ventana: las 6 últimas de cada mapa
    chosen = []
    for m in MAPS:
        chosen += sorted([g for g in games if g.map_name == m], key=lambda g: g.played_at)[-6:]
    ds = build_dataset(db, team)
    assert sorted(ds.games["game_id"]) == sorted(db.games_df().loc[
        db.games_df()["ext_id"].isin([g.ext_id for g in chosen]), "game_id"])

    atk, dfn = Counter(), Counter()
    atk_w, dfn_w = Counter(), Counter()
    side_rounds, side_wins = Counter(), Counter()
    total = wins = 0
    for g in chosen:
        for r in g.rounds:
            total += 1
            wins += r.winner == ME
            side = "atk" if r.attacker == ME else "def"
            side_rounds[side] += 1
            side_wins[side] += r.winner == ME
            if r.plant_site:
                (atk if side == "atk" else dfn)[r.plant_site] += 1
                if r.winner == ME:
                    (atk_w if side == "atk" else dfn_w)[r.plant_site] += 1
    rr = ds.rounds
    assert (len(rr), int(rr["me_won"].sum())) == (total, wins)
    for side in ("atk", "def"):
        sub = rr[rr["me_side"] == side]
        assert (len(sub), int(sub["me_won"].sum())) == (side_rounds[side], side_wins[side])
    pa = plant_analysis(ds)
    got_a = {r.sitio: (r.rondas, r.ganadas) for r in pa["attack"].itertuples()}
    got_d = {r.sitio: (r.rondas, r.ganadas) for r in pa["defense"].itertuples()}
    assert got_a == {s: (atk[s], atk_w[s]) for s in atk}
    assert got_d == {s: (dfn[s], dfn_w[s]) for s in dfn}
    # bajas: primera baja de cada ronda
    fk = fd = nk = nd = 0
    for g in chosen:
        for r in g.rounds:
            ks = sorted([k for k in g.kills if k.round_num == r.round_num], key=lambda k: k.time_ms)
            if ks:
                fk += ks[0].killer_team == ME
                fd += ks[0].victim_team == ME
        nk += sum(k.killer_team == ME for k in g.kills)
        nd += sum(k.victim_team == ME for k in g.kills)
    assert len(heatmap_points(ds, "first_kills")) == fk and len(heatmap_points(ds, "first_deaths")) == fd
    assert len(heatmap_points(ds, "kills")) == nk and len(heatmap_points(ds, "deaths")) == nd


def test_validator_catches_wrong_sides():
    g = make_game(random.Random(1), 0)
    assert validate_game(g.rounds, (ME, OPP), g.score1, g.score2) == []
    for r in g.rounds:  # bandos invertidos: el tipo de victoria deja de cuadrar
        r.attacker = OPP if r.attacker == ME else ME
    assert any("tipo de victoria" in x for x in validate_game(g.rounds, (ME, OPP), g.score1, g.score2))
    g2 = make_game(random.Random(1), 0)
    g2.rounds[3].winner = OPP if g2.rounds[3].winner == ME else ME
    assert any("marcador" in x for x in validate_game(g2.rounds, (ME, OPP), g2.score1, g2.score2))
