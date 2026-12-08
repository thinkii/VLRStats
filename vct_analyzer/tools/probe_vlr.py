"""Inspecciona lo que devuelve realmente vlrdevapi, para ajustar el adaptador de VLR.

Uso:  python -m vct_analyzer.tools.probe_vlr <vlr_team_id>
"""
from __future__ import annotations

import sys


def show(title: str, obj) -> None:
    print(f"\n=== {title}: {type(obj).__name__}")
    for n in [n for n in dir(obj) if not n.startswith("_")]:
        try:
            v = getattr(obj, n)
        except Exception as e:  # noqa: BLE001
            v = f"<error {e}>"
        if callable(v):
            continue
        print(f"  {n} = {str(v)[:110]!r}")


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        return
    import vlrdevapi as vlr
    from vct_analyzer.sources.vlr import _as_list, _series_call

    try:
        from importlib.metadata import version
        print("vlrdevapi", version("vlrdevapi"))
    except Exception:  # noqa: BLE001
        pass
    matches = _as_list(vlr.teams.completed_matches(int(sys.argv[1]), limit=2), "matches")
    print(f"{len(matches)} partidos")
    if not matches:
        return
    show("TeamMatch", matches[0])
    sid = int(matches[0].match_id)
    info = _series_call(vlr, "info", sid)
    show("SeriesInfo", info)
    games = [g for g in info.games if g.played]
    if not games:
        print("sin mapas jugados")
        return
    show("SeriesGame", games[0])
    gid = games[0].game_id
    rd = _series_call(vlr, "rounds", sid, game_id=gid)
    show("RoundsData", rd)
    show("RoundData", rd.rounds[0])
    ps = _series_call(vlr, "players", sid, game_id=gid)
    show("PlayersStats", ps)
    show("player", ps.team1.players[0])
    show("overall", ps.team1.players[0].stats.overall)
    rp = _series_call(vlr, "replay", sid, game_id=gid)
    show("ReplayData", rp)
    rnd = rp.round(1)
    show("ReplayRound", rnd)
    for ev in list(rnd.events)[:5]:
        show("ReplayEvent", ev)
        if ev.actor is not None:
            show("  actor", ev.actor)


if __name__ == "__main__":
    main()
