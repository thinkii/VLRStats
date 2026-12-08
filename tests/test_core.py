import json
import os
import sys
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vct_analyzer import charts  # noqa: E402
from vct_analyzer.analytics import (  # noqa: E402
    build_dataset, density_grid, first_duels_by_player, first_duels_by_zone,
    heatmap_points, map_pool, plant_analysis, player_table, team_summary,
)
from vct_analyzer.db import Database  # noqa: E402
from vct_analyzer.maps import Callout, MapCatalog, MapGeometry, MapInfo  # noqa: E402
from vct_analyzer.models import (  # noqa: E402
    GameRecord, KillRec, MatchRef, PlayerStat, RoundRec, Team,
)
from tests.synth import make_demo_games  # noqa: E402
from vct_analyzer.sources.base import DataSource  # noqa: E402
from vct_analyzer.sources.common import fill_attackers  # noqa: E402
from vct_analyzer.sources.importer import import_path  # noqa: E402
from vct_analyzer.sources.riot import parse_match  # noqa: E402
from vct_analyzer.sync import sync_team  # noqa: E402

V, F = "Team Vitality", "Foe"


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "t.db")
    yield d
    d.close()


@pytest.fixture
def team(db):
    t = Team(None, V, "VIT", ["Vitality"], 2059)
    db.save_team(t)
    return t


def known_game(source="import", ext="g1", played="2026-05-01T18:00:00+00:00") -> GameRecord:
    def k(rn, t, killer, victim, kt, vt, vx, vy, kx=0.5, ky=0.5):
        return KillRec(rn, t, killer, victim, kt, vt, kx, ky, vx, vy)

    return GameRecord(
        source=source, ext_id=ext, map_name="Ascent", team1=V, team2=F, score1=2, score2=1,
        played_at=played, coord_space="unit",
        rounds=[
            RoundRec(1, V, "detonate", V, "A", 40_000, 0.8, 0.2, "v1"),
            RoundRec(2, F, "elimination", V),
            RoundRec(3, V, "defuse", F, "B", 60_000, 0.2, 0.2, "f1", defuse_ms=80_000),
        ],
        kills=[
            k(1, 10_000, "v1", "f1", V, F, 0.1, 0.1), k(1, 20_000, "f2", "v2", F, V, 0.5, 0.5),
            k(2, 12_000, "f1", "v1", F, V, 0.1, 0.1), k(2, 30_000, "f2", "v2", F, V, 0.6, 0.6),
            k(3, 9_000, "v2", "f2", V, F, 0.9, 0.9), k(3, 70_000, "v1", "f1", V, F, 0.3, 0.3),
        ],
        players=[PlayerStat("v1", V, rounds=3, kills=2, deaths=1, score=600, damage=450, kast=70, hs_pct=25)],
    )


# ------------------------------------------------------------------ modelo y BD
def test_json_roundtrip_and_import(db, team, tmp_path):
    g = known_game()
    p = tmp_path / "g.json"
    p.write_text(json.dumps({"games": [g.to_dict()]}))
    c = import_path(p, db, team)
    assert c == {"added": 1, "replaced": 0, "skipped": 0, "errors": 0}
    assert db.counts()["kills"] == 6
    # reimportar el mismo archivo reemplaza, no duplica
    assert import_path(p, db, team)["replaced"] == 1
    assert db.counts()["games"] == 1


def test_duplicate_priority_between_sources(db):
    vlr = known_game("vlr", "9-1", "2026-05-01T20:00:00+00:00")
    assert db.add_game(vlr) == "added"
    riot = known_game("riot", "R1")  # mismo mapa/marcador/equipos, 2 h de diferencia
    assert db.add_game(riot) == "replaced"  # Riot gana a VLR
    assert db.counts()["games"] == 1
    assert db.add_game(known_game("vlr", "9-2")) == "skipped"  # VLR no pisa a Riot
    other = known_game("riot", "R2")
    other.map_name = "Haven"
    assert db.add_game(other) == "added"


def test_fill_attackers():
    rounds = [RoundRec(1, attacker=V), RoundRec(2), RoundRec(13), RoundRec(24), RoundRec(25, attacker=F),
              RoundRec(26), RoundRec(27)]
    fill_attackers(rounds, V, F)
    got = {r.round_num: r.attacker for r in rounds}
    assert got[2] == V and got[13] == F and got[24] == F
    assert got[26] == V and got[27] == F  # prórroga: alterna


def test_riot_parse(team):
    team.riot_puuids = ["p-v1"]
    dto = {
        "matchInfo": {"matchId": "M1", "mapId": "/Game/Maps/Bonsai/Bonsai", "gameStartMillis": 1_780_000_000_000},
        "players": [
            {"puuid": "p-v1", "gameName": "VitOne", "teamId": "Blue", "characterId": "c1",
             "stats": {"score": 400, "roundsPlayed": 2, "kills": 1, "deaths": 0, "assists": 0}},
            {"puuid": "p-f1", "gameName": "FoeOne", "teamId": "Red", "characterId": "c2",
             "stats": {"score": 100, "roundsPlayed": 2, "kills": 0, "deaths": 1, "assists": 0}},
        ],
        "teams": [{"teamId": "Blue", "roundsWon": 2}, {"teamId": "Red", "roundsWon": 0}],
        "roundResults": [
            {"roundNum": 0, "roundResult": "Detonate", "winningTeam": "Blue", "bombPlanter": "p-v1",
             "plantRoundTime": 41000, "plantSite": "A", "plantLocation": {"x": 100, "y": 200},
             "playerStats": [{"puuid": "p-v1", "damage": [{"receiver": "p-f1", "damage": 150, "headshots": 1,
                                                          "bodyshots": 1, "legshots": 0}],
                              "kills": [{"timeSinceRoundStartMillis": 15000, "killer": "p-v1", "victim": "p-f1",
                                         "victimLocation": {"x": 5, "y": 6},
                                         "playerLocations": [{"puuid": "p-v1", "location": {"x": 1, "y": 2}}],
                                         "finishingDamage": {"damageItem": "Vandal"}}]}]},
            {"roundNum": 1, "roundResult": "Elimination", "winningTeam": "Blue", "playerStats": []},
        ],
    }
    g = parse_match(dto, team)
    assert (g.team1, g.team2, g.score1, g.score2) == (V, "Rival", 2, 0)
    assert g.map_name == "Split"
    assert [r.round_num for r in g.rounds] == [1, 2]
    assert g.rounds[0].attacker == V and g.rounds[1].attacker == V  # inferido en la ronda sin plant
    assert g.rounds[0].plant_site == "A" and g.rounds[0].plant_ms == 41000
    kl = g.kills[0]
    assert (kl.killer_x, kl.killer_y, kl.victim_x, kl.victim_y) == (1, 2, 5, 6)
    assert kl.killer_team == V and kl.victim_team == "Rival"
    st = {p.player: p for p in g.players}
    assert st["VitOne"].damage == 150 and st["VitOne"].hs_pct == 50 and st["VitOne"].first_kills == 1


# ------------------------------------------------------------------ analítica con valores conocidos
@pytest.fixture
def ds(db, team):
    db.add_game(known_game())
    return build_dataset(db, team)


def test_first_duels_by_zone(ds):
    t = first_duels_by_zone(ds).set_index("zona")
    a1 = t.loc["Zona A1"]
    assert (a1.primeras_bajas, a1.primeras_muertes, a1.duelos) == (1, 1, 2)
    assert a1.fk_pct == 50 and a1.rondas_ganadas_pct == 50  # ganó la R1, perdió la R2
    assert t.loc["Zona D4"].primeras_bajas == 1
    p = first_duels_by_player(ds).set_index("jugador")
    assert p.loc["v1", "primeras_bajas"] == 1 and p.loc["v2", "primeras_bajas"] == 1


def test_plant_analysis(ds):
    pa = plant_analysis(ds)
    atk = pa["attack"].set_index("sitio")
    assert atk.loc["A", "rondas"] == 1 and atk.loc["A", "win_pct"] == 100
    assert "Sin plant" not in set(atk.index) and "Sin plant" not in set(pa["defense"]["sitio"])
    assert len(atk) == 1 and atk.loc["A", "reparto_pct"] == 100
    dfn = pa["defense"].set_index("sitio")
    assert dfn.loc["B", "rondas"] == 1 and dfn.loc["B", "win_pct"] == 100
    tm = pa["timing"].iloc[0]
    assert tm.plant_s == 40 and tm.fin_s == 85 and tm.post_plant_s == 45 and tm.ganada
    assert pa["summary"]["plant_pct"] == 50
    assert pa["summary"]["rondas_defensa_con_plant_rival"] == 1


def test_summary_trend_players(ds):
    s = team_summary(ds)
    assert s["mapas"] == 1 and s["win_mapa_pct"] == 100
    assert s["win_ataque_pct"] == pytest.approx(50)
    assert s["win_defensa_pct"] == pytest.approx(100)
    assert s["win_pistol_pct"] == pytest.approx(100)  # solo la ronda 1 cuenta
    pt = player_table(ds).set_index("jugador")
    assert pt.loc["v1", "kills"] == 2 and pt.loc["v1", "muertes"] == 1
    assert pt.loc["v1", "acs"] == 200 and pt.loc["v1", "adr"] == 150
    mp = map_pool(ds)
    assert mp.iloc[0]["mapa"] == "Ascent" and mp.iloc[0]["ganados"] == 1


def test_filters_and_heatmap(ds):
    atk = ds.filter(side="atk")
    assert len(atk.rounds) == 2 and set(atk.kills["round_num"]) == {1, 2}
    pts = heatmap_points(ds, "first_deaths")
    assert len(pts) == 1 and pts.iloc[0]["player"] == "v1"
    assert len(heatmap_points(ds, "kills")) == 3
    assert len(heatmap_points(ds, "plants")) == 1
    assert len(heatmap_points(ds, "kills", player="v1")) == 2
    g = density_grid(heatmap_points(ds, "kills"))
    assert g.shape == (96, 96) and g.max() == pytest.approx(1.0)


def test_empty_dataset_is_safe(db, team):
    e = build_dataset(db, team)
    assert e.empty
    for fn in (first_duels_by_zone, first_duels_by_player, map_pool, player_table):
        fn(e)
    plant_analysis(e)
    team_summary(e)
    e.filter(map_name="Ascent", side="atk")
    fig = Figure()
    for fn in (charts.draw_overview, charts.draw_plants):
        fn(fig, e)
    charts.draw_heatmap(fig, e, "Ascent", "kills")
    charts.draw_map_summary(fig, e, "Ascent")


def test_other_team_is_isolated(db, team):
    db.add_game(known_game())
    other = Team(None, "Otro Equipo", "OTR")
    db.save_team(other)
    assert build_dataset(db, other).empty
    assert not build_dataset(db, team).empty


# ------------------------------------------------------------------ geometría
def test_geometry_calibrated_zones_and_inverse():
    info = MapInfo("Test", x_mult=7e-5, y_mult=-7e-5, x_add=0.8, y_add=0.57,
                   callouts=[Callout("A Site", "A", 4000, 1000), Callout("B Site", "B", -3000, 6000)])
    geo = MapGeometry(info)
    u, v = geo.to_uv([4000.0], [1000.0], "riot")
    ux, uy = geo.to_units(u, v, "unit")
    assert ux[0] == pytest.approx(4000) and uy[0] == pytest.approx(1000)
    z = geo.zones([3800.0, -2900.0], [1200.0, 5900.0], "riot")
    assert list(z) == ["A Site", "B Site"]
    z2 = geo.zones(u, v, "unit")  # coordenadas ya normalizadas
    assert list(z2) == ["A Site"]


def test_geometry_fallback_grid():
    rng = np.random.default_rng(0)
    xy = rng.uniform(-5000, 5000, size=(200, 2))
    geo = MapGeometry(None, xy)
    u, v = geo.to_uv(xy[:, 0], xy[:, 1], "riot")
    assert np.nanmin(u) >= -0.05 and np.nanmax(u) <= 1.05
    z = geo.zones(xy[:, 0], xy[:, 1], "riot")
    assert all(s.startswith("Zona ") for s in z)


def test_catalog_codenames():
    c = MapCatalog(None)
    assert c.resolve_name("/Game/Maps/Bonsai/Bonsai") == "Split"
    assert c.resolve_name("/Game/Maps/Ascent/Ascent") == "Ascent"


# ------------------------------------------------------------------ sincronización
class FakeSource(DataSource):
    name, label = "vlr", "Fake"

    def __init__(self):
        self.fetched = []

    def check(self, team):
        pass

    def discover(self, team, since):
        self.since = since
        return [MatchRef("vlr", "100", "2026-05-01T18:00:00+00:00", "Vitality vs Foe")]

    def fetch(self, team, ref, progress=lambda s: None):
        self.fetched.append(ref.ext_id)
        g = known_game("vlr", "100-1")
        g.match_ext_id = "100"
        return [g]


def test_incremental_sync(db, team):
    src = FakeSource()
    r1 = sync_team(db, team, [src])
    assert r1.added == 1 and src.fetched == ["100"] and src.since is None
    r2 = sync_team(db, team, [src])  # nada nuevo: no vuelve a descargar
    assert r2.added == 0 and src.fetched == ["100"]
    assert isinstance(src.since, datetime)  # segunda vez es incremental
    assert sync_team(db, team, [src], full=True).added == 0


def test_synthetic_data_and_every_chart(db, team):
    for g in make_demo_games(V, n_games=6):
        g.source = "vlr"
        db.add_game(g)
    ds = build_dataset(db, team)
    assert len(ds.games) == 6 and not ds.kills.empty
    for size in ((12, 7), (8, 5), (16, 9)):
        fig = Figure(figsize=size)
        for m in ("kills", "deaths", "first_kills", "first_deaths", "plants"):
            assert charts.draw_heatmap(fig, ds, "Ascent", m) >= 0
        charts.draw_heatmap(fig, ds, None, "kills")
        charts.draw_overview(fig, ds)
        charts.draw_plants(fig, ds)
        charts.draw_map_summary(fig, ds, "Ascent")


def test_colors_are_fixed():
    assert charts.ATK == charts.RED and charts.DEF == charts.BLUE
    assert charts.FK == charts.BLUE and charts.FD == charts.RED
    assert charts.MODE_COLOR["first_kills"] == charts.BLUE and charts.MODE_COLOR["first_deaths"] == charts.RED


def test_demo_rows_are_purged_and_parser_bump_redownloads(tmp_path):
    path = tmp_path / "x.db"
    d = Database(path)
    g = make_demo_games(V, n_games=2)
    for x in g:
        d.add_game(x)  # source="demo"
    assert d.counts()["games"] == 2
    d.close()
    d = Database(path)
    assert d.counts()["games"] == 0  # los datos de ejemplo se borran al abrir
    real = known_game()
    d.add_game(real)
    d.set_sync_state(1, "vlr", "ok")
    d.set_meta("parser_version", "old")
    d.close()
    d = Database(path)
    assert d.get_meta("parser_version") == Database.PARSER_VERSION
    assert d.get_sync_state(1, "vlr") == (None, "")


def test_window_last_six_per_map():
    import pandas as pd
    from vct_analyzer.window import last_per_map
    rows = [(i, "Ascent", f"2026-01-{i + 1:02d}T10:00:00+00:00", 1) for i in range(9)]
    rows += [(20 + i, "Breeze", f"2026-02-{i + 1:02d}T10:00:00+00:00", 1) for i in range(3)]
    g = pd.DataFrame(rows, columns=["game_id", "map_name", "played_at", "game_index"])
    out = last_per_map(g, 6)
    assert (out["map_name"] == "Ascent").sum() == 6 and (out["map_name"] == "Breeze").sum() == 3
    assert set(out[out["map_name"] == "Ascent"]["game_id"]) == {3, 4, 5, 6, 7, 8}  # los 6 más recientes


def test_first_duels_player_filter_and_plants(ds):
    from vct_analyzer.analytics.duels import first_duels_by_player
    t = first_duels_by_player(ds, "v1")
    assert list(t["jugador"]) in (["v1"], [])
    fig = Figure()
    charts.draw_plants(fig, ds)
    assert charts.draw_heatmap(fig, ds, "Ascent", "plants", player="v1", side_label="Ataque") == \
        charts.draw_heatmap(fig, ds, "Ascent", "plants", side_label="Ataque")  # el plant ignora el jugador
    assert "Ataque" in fig._suptitle.get_text()


def test_orientation_detection_all_symmetries():
    from vct_analyzer.maps import ORIENT_FUNCS, detect_orientation
    import pandas as pd
    info = MapInfo("T", x_mult=1e-4, y_mult=-1e-4, x_add=0.5, y_add=0.5, callouts=[
        Callout("A Site", "A", 1000, -2000), Callout("B Site", "B", -3000, 1500),
        Callout("C Site", "C", 500, 3000)])
    from vct_analyzer.maps import site_reference
    ref = site_reference(info)
    assert set(ref) == {"A", "B", "C"}
    rng = np.random.default_rng(1)
    for k in range(8):
        inv = next(i for i in range(8) if all(
            np.allclose(ORIENT_FUNCS[i](*ORIENT_FUNCS[k](*pt)), pt) for pt in [(0.2, 0.7), (0.9, 0.1)]))
        rows = []
        for site, (u, v) in ref.items():
            du, dv = ORIENT_FUNCS[inv](u, v)  # datos tal como los entregaría VLR
            for _ in range(5):
                rows.append((site, du + rng.normal(0, .01), dv + rng.normal(0, .01)))
        df = pd.DataFrame(rows, columns=["site", "x", "y"])
        idx, status, err = detect_orientation(info, df)
        assert status == "auto" and idx == k, (k, idx, status)


def test_clock_mode_uses_plant_defuse_pairs():
    from types import SimpleNamespace as NS
    from vct_analyzer.sources.vlr import VLRSource

    def ev(kind, secs):
        return NS(type=NS(value=kind), seconds=secs)
    # lista en orden "al revés": las bajas parecerían cuenta adelante, pero plant(60) > desactivar(20)
    rnd = NS(events=[ev("kill", 5), ev("kill", 30), ev("plant", 60), ev("defuse", 20)])
    assert VLRSource._clock_mode([rnd]) == "down"
    rnd = NS(events=[ev("kill", 30), ev("plant", 20), ev("defuse", 60)])
    assert VLRSource._clock_mode([rnd]) == "up"


def test_operator_modes(db, team):
    g = known_game(source="vlr")
    for kk, w in zip(g.kills, ["Operator", "Vandal", "Operator", "Operator", "Vandal", "Operator"]):
        kk.weapon = w
    db.add_game(g)
    ds = build_dataset(db, team, windowed=False)
    # bajas mías con Operator: R1 v1 (Operator) y R3 v1 (Operator); la de v2 en R3 es Vandal
    pts = heatmap_points(ds, "op_kills")
    assert len(pts) == 2 and set(pts["player"]) == {"v1"}
    assert len(heatmap_points(ds, "op_first_kills")) == 1  # solo R1 (la R3 empieza con una baja de Vandal)
    # muertes mías por un Operator rival: R2 (f1->v1 con Operator) y R2 (f2->v2 con Operator)
    assert len(heatmap_points(ds, "op_deaths_by_rival")) == 1 + 1
    # muertes de jugadores míos que mataron con Operator esa ronda: v1 en R2 no mató con Op en R2 -> 0
    assert len(heatmap_points(ds, "op_deaths")) == 0
    assert len(heatmap_points(ds, "op_kills", player="v2")) == 0
    from vct_analyzer.analytics.duels import first_duels_by_zone
    assert first_duels_by_zone(ds, op_only=True)["duelos"].sum() == 2  # R1 y R2 se abrieron con Operator
    fig = Figure()
    for m in ("op_kills", "op_first_kills", "op_deaths", "op_first_deaths", "op_deaths_by_rival"):
        charts.draw_heatmap(fig, ds, "Ascent", m)


def test_planned_parallel_sync_downloads_only_needed(db, team):
    """12 mapas de Ascent en 12 series: solo se descargan los 6 más recientes."""
    from vct_analyzer.sources.base import DataSource

    class Fake(DataSource):
        name, label = "vlr", "VLR"
        fetched: list = []

        def check(self, team): pass

        def discover(self, team, since):
            return [MatchRef("vlr", str(100 + i), f"2026-03-{i + 1:02d}T10:00:00+00:00", f"m{i}", {})
                    for i in range(12)][::-1]

        def plan_games(self, ref):
            i = int(ref.ext_id) - 100
            return [{"gid": 1, "map": "Ascent", "played_at": ref.played_at, "order": 1,
                     "ext_id": f"{ref.ext_id}-1"}]

        def fetch_game(self, team, ref, gid, progress=lambda s: None):
            Fake.fetched.append(ref.ext_id)
            g = known_game(source="vlr", ext=f"{ref.ext_id}-1", played=ref.played_at)
            g.match_ext_id = ref.ext_id
            g.score2 = int(ref.ext_id) - 100  # cada mapa distinto, para que no se tomen por duplicados
            return g

        def fetch(self, *a, **k): raise AssertionError

    rep = sync_team(db, team, [Fake()], full=True)
    assert rep.added == 6 and not rep.errors
    assert sorted(Fake.fetched) == [str(100 + i) for i in range(6, 12)]  # los 6 más recientes
    Fake.fetched.clear()
    assert sync_team(db, team, [Fake()], full=True).added == 0 and Fake.fetched == []  # nada que repetir


def test_delete_team_data_keeps_shared_games(db, team):
    koi = Team(None, "KOI Fenix", "KOI", [], None)
    db.save_team(koi)
    koi = db.get_team("KOI Fenix")
    only_koi = known_game(source="vlr", ext="k1")
    only_koi.team1, only_koi.team2 = "KOI Fenix", "Rival X"
    for r in only_koi.rounds:
        r.winner = "KOI Fenix"
    shared = known_game(source="vlr", ext="s1", played="2026-05-02T18:00:00+00:00")
    shared.team1, shared.team2 = V, "KOI Fenix"
    shared.score2 = 7
    for g in (only_koi, shared):
        db.add_game(g)
    db.set_sync_state(koi.id, "vlr", "ok")
    res = db.delete_team_data(koi, remove_team=True)
    assert res == {"borrados": 1, "compartidos": 1}
    assert db.get_team("KOI Fenix") is None
    assert db.counts()["games"] == 1  # el mapa Vitality–KOI se conserva para Vitality
    assert build_dataset(db, team, windowed=False).games.shape[0] == 1
