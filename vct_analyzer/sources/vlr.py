"""Fuente: VLR.gg a través de la librería de la comunidad `vlrdevapi`.

ESTADO: adaptador de mejor esfuerzo. Se escribió con la documentación pública de
vlrdevapi, pero NO se ha podido probar contra VLR.gg en vivo (el entorno de desarrollo
no tenía red para instalar la librería). Los campos no documentados se leen de forma
defensiva y, si algo falla en un mapa, ese mapa se guarda sin eventos en vez de abortar
la sincronización. Usa `python -m vct_analyzer.tools.probe_vlr <team_id>` para ver qué
devuelve realmente la librería y ajustar este fichero.

Respeta el servidor: vlrdevapi limita a ~3 peticiones/s por defecto. Revisa también los
términos de uso de VLR.gg antes de redistribuir datos.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable, Optional

from ..validate import validate_game
from ..models import GameRecord, KillRec, MatchRef, PlayerStat, RoundRec, Team, normalize
from .base import DataSource, SourceUnavailable
from .common import fill_attackers, iso_utc


def _g(obj: Any, *names: str, default=None):
    """Primer atributo (o clave) existente y no nulo."""
    for n in names:
        v = obj.get(n) if isinstance(obj, dict) else getattr(obj, n, None)
        if v is not None:
            return v
    return default


def _as_list(res: Any, *names: str) -> list:
    """vlrdevapi unas veces devuelve una lista y otras un objeto contenedor (modelo) que
    tiene la lista dentro (p. ej. `.matches`). Acepta ambas formas."""
    if res is None:
        return []
    if isinstance(res, (list, tuple)):
        # una lista de pares ('campo', valor) es un modelo iterado, no una lista de partidos
        if res and all(isinstance(x, tuple) and len(x) == 2 and isinstance(x[0], str) for x in res):
            return _as_list(dict(res), *names)
        return list(res)
    for n in names + ("matches", "items", "results", "data", "maps", "games"):
        v = res.get(n) if isinstance(res, dict) else getattr(res, n, None)
        if isinstance(v, (list, tuple)):
            return list(v)
    try:  # modelo iterable de pares (pydantic, dataclass convertido...)
        d = dict(res)
    except (TypeError, ValueError):
        return []
    for v in d.values():
        if isinstance(v, (list, tuple)) and v:
            return list(v)
    return []


def _enum_value(v: Any) -> str:
    return str(getattr(v, "value", v) or "").lower()


def _clock_ms(v: Any) -> int:
    """'1:23' | '0:45.5' | segundos | milisegundos -> milisegundos."""
    if v is None:
        return 0
    if isinstance(v, str):
        try:
            parts = v.strip().split(":")
            secs = 0.0
            for p in parts:
                secs = secs * 60 + float(p)
            return int(secs * 1000)
        except ValueError:
            return 0
    v = float(v)
    return int(v if v > 1000 else v * 1000)


def _resolve(vlr, group: str, func: str):
    """vlrdevapi expone funciones como vlrdevapi.<group>.<func> y vlrdevapi.<group>(id).<func>."""
    grp = getattr(vlr, group, None)
    if grp is not None and hasattr(grp, func):
        return getattr(grp, func)
    return None


def _series_call(vlr, func: str, series_id: int, **kw):
    """Llama a la función `func` de series para un partido (vlrdevapi 3.1.x).

    Formas que admite la librería: vlr.series(id).<func>(game_id=...) y
    vlr.series.<func>(series_id=id, game_id=...). Se prueban las dos."""
    errors: list[str] = []
    try:
        f = getattr(vlr.series(series_id), func, None)
        if callable(f):
            return f(**kw)
        errors.append(f"vlr.series(id) no tiene {func}")
    except (AttributeError, TypeError) as e:
        errors.append(f"vlr.series(id).{func}: {type(e).__name__}: {e}")
    f = getattr(vlr.series, func, None)
    if callable(f):
        return f(series_id=series_id, **kw)
    errors.append(f"vlr.series.{func} no existe")
    raise AttributeError(f"no hay forma de llamar series.{func}: " + " | ".join(errors))



def _pct(v: Any) -> Optional[float]:
    """Porcentaje en 0..100 (VLR puede dar 0.78 o 78)."""
    if v is None:
        return None
    try:
        f = float(str(v).replace("%", ""))
    except ValueError:
        return None
    return f * 100 if 0 <= f <= 1 else f


class VLRSource(DataSource):
    name = "vlr"
    label = "VLR.gg (vlrdevapi)"

    def __init__(self, limit: Optional[int] = 40):
        self.limit = limit

    def check(self, team: Team) -> None:
        try:
            import vlrdevapi  # noqa: F401
        except ImportError as e:
            raise SourceUnavailable("Falta la librería vlrdevapi (pip install vlrdevapi).") from e
        if team.vlr_team_id is None:
            raise SourceUnavailable(f"{team.name} no tiene ID de equipo de VLR.gg (vlr.gg/team/<id>).")

    # ------------------------------------------------------------------ descubrir
    def discover(self, team: Team, since: Optional[datetime]) -> list[MatchRef]:
        import vlrdevapi as vlr

        fn = _resolve(vlr, "teams", "completed_matches")
        matches = fn(team.vlr_team_id, limit=self.limit) if fn else \
            vlr.team(team.vlr_team_id).completed_matches(limit=self.limit)
        refs: list[MatchRef] = []
        bad: list[str] = []
        checked = False
        for m in _as_list(matches, "matches"):
            t1, t2 = _g(m, "team1"), _g(m, "team2")
            # Comprobación de seguridad: el ID de VLR debe ser realmente de este equipo.
            if not checked and t1 is not None and t2 is not None:
                mine = t1 if _g(t1, "team_id", "id") == team.vlr_team_id else t2
                if _g(mine, "team_id", "id") == team.vlr_team_id and not (
                    team.matches(_g(mine, "name")) or team.matches(_g(mine, "tag"))
                ):
                    raise SourceUnavailable(
                        f"El ID de VLR {team.vlr_team_id} corresponde a '{_g(mine, 'name')}', "
                        f"no a {team.name}. Corrígelo en la ficha del equipo."
                    )
                checked = True
            when = _g(m, "match_datetime")
            if since and isinstance(when, datetime) and iso_utc(when) < iso_utc(since):
                continue
            mid = _g(m, "match_id", "id")
            if mid is None:  # intentar sacarlo de la URL: vlr.gg/<id>/...
                found = re.search(r"vlr\.gg/(\d+)", str(_g(m, "match_url", "url", default="")))
                mid = found.group(1) if found else None
            if mid is None:
                bad.append(repr(m)[:400])
                continue
            refs.append(MatchRef(
                source=self.name, ext_id=str(mid),
                played_at=iso_utc(when) if isinstance(when, datetime) else "",
                label=f"{_g(t1, 'name', 'tag', default='?')} vs {_g(t2, 'name', 'tag', default='?')}",
                extra={"event": _g(m, "tournament_name", default="") or "",
                       "stage": _g(m, "phase", "series", default="") or ""},
            ))
        if bad and not refs:
            try:
                from importlib.metadata import version
                ver = version("vlrdevapi")
            except Exception:  # noqa: BLE001
                ver = "?"
            raise SourceUnavailable(
                f"vlrdevapi {ver} devolvió {len(bad)} partidos sin identificador (¿cambió el HTML de "
                f"VLR.gg?). Primer elemento: {bad[0]}"
            )
        return sorted(refs, key=lambda r: r.played_at, reverse=True)  # más recientes primero

    # ------------------------------------------------------------------ descargar
    _sampled = False  # solo una muestra de diagnóstico por sincronización

    def _prepare(self, ref: MatchRef) -> Optional[dict]:
        """Pide la ficha de la serie (1 petición) y la guarda en la referencia. None = no válida."""
        if "_prep" in ref.extra:
            return ref.extra["_prep"]
        import vlrdevapi as vlr

        sid = int(ref.ext_id)
        info = _series_call(vlr, "info", sid)
        t1, t2 = _g(info, "team1"), _g(info, "team2")
        tn = (str(_g(t1, "name", default="") or ""), str(_g(t2, "name", default="") or ""))
        forfeit = _g(info, "forfeit")
        if forfeit is not None and _g(forfeit, "forfeited", default=False):
            ref.extra["_prep"] = None
            return None
        names: dict = {}
        for t, n in ((t1, tn[0]), (t2, tn[1])):
            for key in (_g(t, "id"), normalize(_g(t, "name")), normalize(_g(t, "tag"))):
                if key not in (None, ""):
                    names[key] = n
        when = _g(info, "datetime")
        games = [g for g in (_g(info, "games", default=[]) or [])
                 if isinstance(_g(g, "game_id"), int) and _g(g, "played", default=True)]
        prep = {
            "sid": sid, "tn": tn, "names": names, "games": games,
            "played": iso_utc(when) if isinstance(when, datetime) else ref.played_at,
            "event": str(_g(info, "event_name", default="") or ref.extra.get("event", "")),
            "stage": str(_g(info, "stage", default="") or ref.extra.get("stage", "")),
        }
        ref.extra["_prep"] = prep
        return prep

    def plan_games(self, ref: MatchRef) -> list[dict]:
        """Mapas jugados de un partido SIN descargar sus rondas: gid, mapa, fecha, orden."""
        prep = self._prepare(ref)
        if not prep:
            return []
        out = []
        for i, g in enumerate(prep["games"], start=1):
            order = _g(g, "order")
            out.append({
                "gid": int(_g(g, "game_id")), "map": str(_g(g, "map_name", default="") or ""),
                "played_at": prep["played"], "order": order if isinstance(order, int) else i,
                "ext_id": f"{prep['sid']}-{int(_g(g, 'game_id'))}",
            })
        return out

    def fetch_game(self, team: Team, ref: MatchRef, gid: int,
                   progress: Callable[[str], None] = lambda s: None) -> Optional[GameRecord]:
        import vlrdevapi as vlr

        prep = self._prepare(ref)
        if not prep:
            return None
        game = next((g for g in prep["games"] if _g(g, "game_id") == gid), None)
        if game is None:
            return None
        return self._parse_game(vlr, prep["sid"], game, prep["names"], prep["tn"], prep["played"],
                                prep["event"], prep["stage"], progress)

    def fetch(self, team: Team, ref: MatchRef,
              progress: Callable[[str], None] = lambda s: None) -> list[GameRecord]:
        prep = self._prepare(ref)
        if not prep:
            return []
        progress(f"  {prep['tn'][0]} vs {prep['tn'][1]}")
        out: list[GameRecord] = []
        for game in prep["games"]:
            gid = int(_g(game, "game_id"))
            try:
                rec = self.fetch_game(team, ref, gid, progress)
                if rec is not None:
                    out.append(rec)
            except Exception as e:  # un mapa roto no debe tumbar el partido entero
                progress(f"  ⚠ mapa {gid} de la serie {prep['sid']}: {type(e).__name__}: {e}")
        return out

    def _parse_game(self, vlr, sid, game, names, tn, played, event, stage, progress) -> GameRecord:
        gid = int(_g(game, "game_id"))
        rd = _series_call(vlr, "rounds", sid, game_id=gid)
        rows = list(_g(rd, "rounds", default=[]) or [])
        if not rows:
            raise ValueError("sin datos de rondas")
        sc1, sc2 = _g(game, "team1_score"), _g(game, "team2_score")
        if sc1 is None or sc2 is None:
            sc1, sc2 = _g(rows[-1], "team1_score", default=0), _g(rows[-1], "team2_score", default=0)

        # Ganador de cada ronda de dos formas: por nombre y por el marcador acumulado. Se usa
        # la que cuadre con el resultado final del mapa; si discrepan, se avisa en el Registro.
        rows = sorted(rows, key=lambda r: int(_g(r, "round_number", default=0) or 0))
        by_name, by_score = [], []
        p1 = p2 = 0
        for r in rows:
            wname = _g(r, "winner_team_name") or names.get(_g(r, "winner_team_id"), "")
            by_name.append(names.get(normalize(wname), wname) if wname else "")
            s1, s2 = _g(r, "team1_score"), _g(r, "team2_score")
            w = ""
            if isinstance(s1, int) and isinstance(s2, int):
                if s1 == p1 + 1 and s2 == p2:
                    w = tn[0]
                elif s2 == p2 + 1 and s1 == p1:
                    w = tn[1]
                p1, p2 = s1, s2
            by_score.append(w)

        def fits(ws: list[str]) -> bool:
            return ws.count(tn[0]) == int(sc1 or 0) and ws.count(tn[1]) == int(sc2 or 0)

        if fits(by_score):
            winners = by_score
        elif fits(by_name):
            winners = by_name
        else:
            winners = [a or b for a, b in zip(by_name, by_score)]
            progress(f"  ⚠ mapa {gid}: las rondas no cuadran con el marcador {sc1}-{sc2} "
                     f"(por nombre {by_name.count(tn[0])}-{by_name.count(tn[1])}, "
                     f"por marcador {by_score.count(tn[0])}-{by_score.count(tn[1])})")
        if fits(by_score) and by_name != by_score:
            diff = sum(1 for a, b in zip(by_name, by_score) if a and a != b)
            if diff:
                progress(f"  ⚠ mapa {gid}: {diff} rondas con ganador distinto por nombre; se usa el marcador")

        rounds: list[RoundRec] = []
        for r, winner in zip(rows, winners):
            side = str(_g(r, "side", default="") or "").lower()
            attacker = None
            if winner and side.startswith(("att", "atk")):
                attacker = winner
            elif winner and side.startswith("def"):
                attacker = tn[1] if winner == tn[0] else tn[0]
            rounds.append(RoundRec(
                round_num=int(_g(r, "round_number")), winner=winner,
                win_type=self._win_type(_g(r, "win_type")), attacker=attacker,
            ))
        by_num = {r.round_num: r for r in rounds}

        kills: list[KillRec] = []
        space = "unit"
        try:
            kills, space = self._replay(vlr, sid, gid, by_num, names, tn, progress)
        except Exception as e:  # noqa: BLE001
            progress(f"  ⚠ sin replay del mapa {gid}: {type(e).__name__}: {e}")
        fill_attackers(rounds, tn[0], tn[1])
        for issue in validate_game(rounds, tn, sc1, sc2):
            progress(f"  ⚠ mapa {gid}: {issue}")

        players: list[PlayerStat] = []
        try:
            players = self._players(vlr, sid, gid, names, len(rows))
        except Exception as e:  # noqa: BLE001
            progress(f"  ⚠ sin estadísticas de jugadores del mapa {gid}: {type(e).__name__}: {e}")

        return GameRecord(
            source=self.name, ext_id=f"{sid}-{gid}", match_ext_id=str(sid),
            map_name=str(_g(game, "map_name", default="") or ""), played_at=played,
            team1=tn[0], team2=tn[1], score1=int(sc1 or 0), score2=int(sc2 or 0),
            event=event, stage=stage, game_index=int(_g(game, "order", default=1) or 1),
            coord_space=space, rounds=rounds, kills=kills, players=players,
        )

    @staticmethod
    def _win_type(v: Any) -> str:
        text = f"{_enum_value(v)} {str(_g(v, 'full_name', default='') or '').lower()}"
        if any(k in text for k in ("explo", "detonat", "boom")):
            return "detonate"
        if "defus" in text:
            return "defuse"
        if "elim" in text:
            return "elimination"
        if "time" in text:
            return "time"
        return "other"

    @staticmethod
    def _team_from(val: Any, names: dict, tn) -> str:
        """Nombre completo del equipo a partir de lo que devuelva VLR (nombre, siglas, id, team1/2)."""
        if val is None:
            return ""
        if isinstance(val, int) and val in names:
            return names[val]
        sv = str(val).strip()
        if names.get(normalize(sv)):
            return names[normalize(sv)]
        if sv.lower() in ("team1", "t1", "1"):
            return tn[0]
        if sv.lower() in ("team2", "t2", "2"):
            return tn[1]
        return ""

    @staticmethod
    def _clock_mode(rounds: list) -> str:
        """¿El reloj de VLR cuenta hacia atrás (tiempo restante) o hacia delante?

        Pista causal (no depende del orden de la lista): el plant ocurre ANTES que la
        explosión o el desactivado. Si su reloj es mayor, cuenta atrás. Si no hay pares,
        se mira el orden de las bajas."""
        down = up = 0
        for rr in rounds:
            evs = _g(rr, "events", default=[]) or []
            plant = [_g(e, "seconds") for e in evs if _enum_value(_g(e, "type")) == "plant"]
            end = [_g(e, "seconds") for e in evs if _enum_value(_g(e, "type")) in ("defuse", "boom")]
            plant = [p for p in plant if p is not None]
            end = [p for p in end if p is not None]
            if plant and end:
                if plant[0] > end[0]:
                    down += 1
                elif plant[0] < end[0]:
                    up += 1
        if down != up:
            return "down" if down > up else "up"
        for rr in rounds:
            secs = [_g(e, "seconds") for e in _g(rr, "events", default=[]) or []
                    if _enum_value(_g(e, "type")) == "kill" and _g(e, "seconds") is not None]
            if len(secs) >= 2:
                if secs[0] > secs[-1]:
                    down += 1
                elif secs[0] < secs[-1]:
                    up += 1
        return "down" if down >= up else "up"

    @staticmethod
    def _event_ms(ev: Any, mode: str) -> int:
        """Milisegundos transcurridos desde el inicio de la ronda (el reloj de ronda dura 100 s)."""
        secs = _g(ev, "seconds")
        if secs is None:
            secs = _clock_ms(_g(ev, "clock")) / 1000
        secs = float(secs)
        elapsed = max(0.0, 100.0 - secs) if mode == "down" and secs <= 100 else secs
        return int(elapsed * 1000)

    def _replay(self, vlr, sid, gid, by_num, names, tn, progress):
        replay = _series_call(vlr, "replay", sid, game_id=gid)
        rrounds = list(_g(replay, "rounds", default=[]) or [])
        if not rrounds:
            raise ValueError("el replay no trae rondas")
        mode = self._clock_mode(rrounds)
        side_conflicts = 0
        kills: list[KillRec] = []
        for rr in rrounds:
            r = by_num.get(int(_g(rr, "round_number", default=-1)))
            if r is None:
                continue
            att = self._team_from(_g(rr, "attacking"), names, tn)
            if att:
                if r.attacker and r.attacker != att:
                    side_conflicts += 1
                r.attacker = att
            for ev in _g(rr, "events", default=[]) or []:
                kind = _enum_value(_g(ev, "type"))
                t_ms = self._event_ms(ev, mode)
                actor, victim = _g(ev, "actor"), _g(ev, "victim")
                if kind == "kill" and victim is not None:
                    kills.append(KillRec(
                        round_num=r.round_num, time_ms=t_ms,
                        killer=str(_g(actor, "name", default="") or ""),
                        victim=str(_g(victim, "name", default="") or ""),
                        killer_team=self._team_from(_g(actor, "team"), names, tn),
                        victim_team=self._team_from(_g(victim, "team"), names, tn),
                        # from_* = posición de quien mata, pos_* = de la víctima; si faltan, x/y del actor
                        killer_x=_g(ev, "from_x", default=_g(actor, "x")),
                        killer_y=_g(ev, "from_y", default=_g(actor, "y")),
                        victim_x=_g(ev, "pos_x", default=_g(victim, "x")),
                        victim_y=_g(ev, "pos_y", default=_g(victim, "y")),
                        weapon=str(_g(ev, "cause", default="") or ""),
                    ))
                elif kind == "plant":
                    r.plant_ms = t_ms
                    r.plant_site = (str(_g(ev, "site", default="") or "") or None)
                    r.plant_x = _g(ev, "pos_x", default=_g(actor, "x"))
                    r.plant_y = _g(ev, "pos_y", default=_g(actor, "y"))
                    r.planter = str(_g(actor, "name", default="") or "") or None
                    pt = self._team_from(_g(actor, "team"), names, tn)
                    if pt:  # solo el equipo atacante planta: dato directo del bando
                        if r.attacker and r.attacker != pt:
                            side_conflicts += 1
                        r.attacker = pt
                elif kind == "defuse":
                    r.defuse_ms = t_ms
        if side_conflicts:
            progress(f"  ⚠ mapa {gid}: el bando de {side_conflicts} rondas no coincide entre la tabla de rondas y el replay (se usa el del replay)")
        kills.sort(key=lambda k: (k.round_num, k.time_ms))
        if not kills:
            raise ValueError(f"el replay no trae bajas (rondas={len(rrounds)})")
        # Coordenadas: la rejilla de minimapa de VLR es 1024x1024 con (0,0) arriba a la izquierda.
        vals = [v for k in kills for v in (k.killer_x, k.killer_y, k.victim_x, k.victim_y) if v is not None]
        scale = 1024.0 if vals and max(abs(v) for v in vals) > 1.5 else 1.0
        if scale != 1.0:
            for k in kills:
                for a in ("killer_x", "killer_y", "victim_x", "victim_y"):
                    v = getattr(k, a)
                    setattr(k, a, None if v is None else float(v) / scale)
            for r in by_num.values():
                r.plant_x = None if r.plant_x is None else float(r.plant_x) / scale
                r.plant_y = None if r.plant_y is None else float(r.plant_y) / scale
        if not VLRSource._sampled:  # una vez por sincronización: datos crudos para verificar supuestos
            VLRSource._sampled = True
            k0 = kills[0]
            progress(f"  ℹ replay: reloj={'cuenta atrás' if mode == 'down' else 'cuenta adelante'}, "
                     f"primera baja t={k0.time_ms / 1000:.0f}s {k0.killer}->{k0.victim} "
                     f"({k0.killer_team}->{k0.victim_team}), pos víctima=({k0.victim_x:.2f},{k0.victim_y:.2f})"
                     if k0.victim_x is not None else "  ℹ replay sin posiciones en las bajas")
        return kills, "unit"

    def _players(self, vlr, sid, gid, names, n_rounds) -> list[PlayerStat]:
        ps = _series_call(vlr, "players", sid, game_id=gid)
        out: list[PlayerStat] = []
        for tp in (_g(ps, "team1"), _g(ps, "team2")):
            if tp is None:
                continue
            tname = names.get(_g(tp, "team_id")) or names.get(normalize(_g(tp, "team_name"))) \
                or str(_g(tp, "team_name", default="") or "")
            for p in _g(tp, "players", default=[]) or []:
                name = _g(p, "name")
                stats = _g(p, "stats")
                s = _g(stats, "overall", default=stats)
                if not name or s is None:
                    continue
                agents = _g(p, "agents", default=[])
                agents = ", ".join(map(str, agents)) if isinstance(agents, (list, tuple)) else str(agents or "")
                acs, adr = _g(s, "acs"), _g(s, "adr")
                out.append(PlayerStat(
                    player=str(name), team=tname, agent=agents, rounds=n_rounds,
                    kills=int(_g(s, "kills", default=0) or 0), deaths=int(_g(s, "deaths", default=0) or 0),
                    assists=int(_g(s, "assists", default=0) or 0),
                    score=int(round(float(acs) * n_rounds)) if acs is not None else None,
                    damage=int(round(float(adr) * n_rounds)) if adr is not None else None,
                    kast=_pct(_g(s, "kast")), hs_pct=_pct(_g(s, "hs_percent")),
                    first_kills=_g(s, "first_kills"), first_deaths=_g(s, "first_deaths"),
                ))
        return out
