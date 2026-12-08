"""El adaptador de VLR frente a una librería simulada con la forma documentada de
vlrdevapi 3.1.x: `vlr.series(id)` devuelve un namespace con info/rounds/players/replay
(NO tiene `matches`), los mapas salen de info().games y las posiciones usan la rejilla
de minimapa de 1024 px."""
import os
import sys
import types
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vct_analyzer.models import MatchRef, Team  # noqa: E402
from vct_analyzer.sources.vlr import VLRSource, _as_list, _series_call  # noqa: E402

VIT, FOE = "Team Vitality", "Foe"


class Kind:
    def __init__(self, v, full=""):
        self.value, self.full_name = v, full or v


def ev(kind, secs, actor, victim=None, team_a=VIT, team_v=FOE, **kw):
    return NS(type=Kind(kind), clock=f"{secs // 60}:{secs % 60:02d}", seconds=secs,
              actor=NS(name=actor, team=team_a, x=1.0, y=1.0),
              victim=NS(name=victim, team=team_v, x=2.0, y=2.0) if victim else None,
              cause=kw.get("cause", ""), site=kw.get("site", ""),
              pos_x=kw.get("pos_x"), pos_y=kw.get("pos_y"),
              from_x=kw.get("from_x"), from_y=kw.get("from_y"))


class FakeSeries:
    def info(self):
        return NS(
            team1=NS(id=2059, name=VIT, tag="VIT"), team2=NS(id=1, name=FOE, tag="FOE"),
            score1=2, score2=0, event_name="VCT Test", stage="Groups", datetime=None,
            forfeit=NS(forfeited=False),
            games=[NS(game_id=101, order=1, map_name="Ascent", played=True, team1_score=2, team2_score=1),
                   NS(game_id=102, order=2, map_name="Haven", played=False, team1_score=None, team2_score=None)],
        )

    def rounds(self, game_id):
        return NS(team1=VIT, team2=FOE, rounds=[
            NS(round_number=1, winner_team_name=VIT, winner_team_id=2059,
               win_type=Kind("spike_detonated", "Spike Detonated"), side="Attack", team1_score=1, team2_score=0),
            NS(round_number=2, winner_team_name=FOE, winner_team_id=1,
               win_type=Kind("elimination", "Eliminated"), side="Defense", team1_score=1, team2_score=1),
            NS(round_number=3, winner_team_name=VIT, winner_team_id=2059,
               win_type=Kind("defuse", "Spike Defused"), side="Defense", team1_score=2, team2_score=1),
        ])

    def players(self, game_id):
        def pl(n, agent):
            return NS(name=n, agents=[agent], stats=NS(overall=NS(
                acs=250.0, kills=20, deaths=10, assists=5, kast=78.0, adr=160.0, hs_percent=25.0,
                first_kills=3, first_deaths=1)))
        return NS(map_name="Ascent",
                  team1=NS(team_id=2059, team_name=VIT, team_short="VIT", players=[pl("v1", "Jett"), pl("v2", "Sova")]),
                  team2=NS(team_id=1, team_name=FOE, team_short="FOE", players=[pl("f1", "Omen")]))

    def replay(self, game_id):
        r1 = NS(round_number=1, attacking=VIT, events=[
            ev("kill", 85, "v1", "f1", pos_x=204.8, pos_y=307.2, from_x=256.0, from_y=358.4, cause="Vandal"),
            ev("kill", 60, "f2", "v2", team_a=FOE, team_v=VIT, pos_x=614.4, pos_y=614.4, from_x=512.0, from_y=512.0),
            ev("plant", 47, "v1", pos_x=716.8, pos_y=204.8, site="A"),
        ])
        r2 = NS(round_number=2, attacking=VIT, events=[
            ev("kill", 90, "f1", "v1", team_a=FOE, team_v=VIT, pos_x=102.4, pos_y=921.6, from_x=102.4, from_y=819.2),
            ev("kill", 40, "f2", "v2", team_a=FOE, team_v=VIT, pos_x=300.0, pos_y=300.0, from_x=300.0, from_y=300.0),
        ])
        r3 = NS(round_number=3, attacking=FOE, events=[
            ev("kill", 80, "v2", "f2", pos_x=900.0, pos_y=900.0, from_x=800.0, from_y=800.0),
            ev("defuse", 20, "v1"),
        ])
        return NS(num_rounds=3, rounds=[r1, r2, r3])

    def round(self, n):  # pragma: no cover
        raise AssertionError("el adaptador debe usar replay.rounds, no replay.round(n)")


@pytest.fixture
def fake_vlr(monkeypatch):
    mod = types.ModuleType("vlrdevapi")

    class SeriesNamespace:  # como en 3.1.2: se llama con el id; NO tiene .matches
        def __call__(self, series_id):
            return FakeSeries()

    mod.series = SeriesNamespace()
    monkeypatch.setitem(sys.modules, "vlrdevapi", mod)
    return mod


def test_series_call_namespace_and_missing(fake_vlr):
    assert _series_call(fake_vlr, "info", 1).score1 == 2
    with pytest.raises(AttributeError):
        _series_call(fake_vlr, "matches", 1)  # no existe en 3.1.2: error claro, no un crash raro


def test_as_list_accepts_containers():
    class C:
        matches = [1, 2]

    assert _as_list(C()) == [1, 2] and _as_list([3]) == [3] and _as_list(None) == []


def test_fetch_parses_map(fake_vlr):
    team = Team(1, VIT, "VIT", ["Vitality"], 2059)
    ref = MatchRef("vlr", "555", "2026-05-01T18:00:00+00:00", "x", {})
    logs = []
    VLRSource._sampled = False
    games = VLRSource().fetch(team, ref, logs.append)
    assert len(games) == 1, logs  # el mapa no jugado se descarta
    g = games[0]
    assert (g.map_name, g.team1, g.team2, g.score1, g.score2) == ("Ascent", VIT, FOE, 2, 1)
    assert (g.event, g.stage, g.coord_space, g.ext_id) == ("VCT Test", "Groups", "unit", "555-101")
    assert len(g.kills) == 5

    k = g.kills[0]  # posiciones: rejilla 1024 -> 0..1
    assert (k.killer_team, k.victim_team) == (VIT, FOE)
    assert (k.victim_x, k.victim_y) == (pytest.approx(0.2), pytest.approx(0.3))
    assert (k.killer_x, k.killer_y) == (pytest.approx(0.25), pytest.approx(0.35))
    # reloj en cuenta atrás: quedan 85 s -> han pasado 15 s
    assert k.time_ms == 15_000 and g.kills[1].time_ms == 40_000

    r = {x.round_num: x for x in g.rounds}
    assert r[1].plant_site == "A" and r[1].plant_ms == 53_000 and r[1].win_type == "detonate"
    assert r[1].plant_x == pytest.approx(0.7) and r[1].planter == "v1"
    assert r[2].win_type == "elimination" and r[3].win_type == "defuse" and r[3].defuse_ms == 80_000
    assert [r[i].attacker for i in (1, 2, 3)] == [VIT, VIT, FOE]  # de replay.attacking

    p = {x.player: x for x in g.players}
    assert p["v1"].team == VIT and p["f1"].team == FOE and p["v1"].agent == "Jett"
    assert p["v1"].kast == 78 and p["v1"].score == 750 and p["v1"].damage == 480 and p["v1"].rounds == 3
    assert any("replay" in line for line in logs)  # muestra de diagnóstico emitida


def test_forfeit_is_skipped(fake_vlr, monkeypatch):
    monkeypatch.setattr(FakeSeries, "info", lambda self: NS(
        team1=NS(id=1, name=VIT, tag="VIT"), team2=NS(id=2, name=FOE, tag="F"),
        forfeit=NS(forfeited=True), games=[]))
    ref = MatchRef("vlr", "9", "", "", {})
    assert VLRSource().fetch(Team(1, VIT), ref) == []


def test_winner_taken_from_running_score_when_names_disagree(fake_vlr, monkeypatch):
    """Si el nombre del ganador no cuadra, el marcador acumulado decide y se avisa."""
    def rounds(self, game_id):
        mk = lambda n, w, a, b: NS(round_number=n, winner_team_name=w, winner_team_id=None,
                                   win_type=Kind("elimination"), side="Attack", team1_score=a, team2_score=b)
        return NS(team1=VIT, team2=FOE, rounds=[mk(1, "???", 1, 0), mk(2, "???", 2, 0), mk(3, "???", 2, 1)])
    monkeypatch.setattr(FakeSeries, "rounds", rounds)
    logs = []
    VLRSource._sampled = False
    g = VLRSource().fetch(Team(1, VIT, "VIT", ["Vitality"], 2059),
                          MatchRef("vlr", "555", "2026-05-01T18:00:00+00:00", "x", {}), logs.append)[0]
    assert [r.winner for r in g.rounds] == [VIT, VIT, FOE]
