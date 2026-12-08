"""Fuente: API oficial de Riot (val-match-v1).

Requisitos y límites (importante):
  * Hace falta una clave de PRODUCCIÓN aprobada por Riot. Las claves personales y de
    desarrollo no tienen acceso a la API de VALORANT.
  * No está confirmado que las partidas de VCT estén accesibles por esta API pública.
    Esta fuente consulta el historial por PUUID de los jugadores que configures en el
    equipo; si la API no devuelve esas partidas, simplemente no se añadirá nada.
  * La API no incluye nombres de equipo, solo "Blue"/"Red". El equipo seguido se
    identifica porque contiene alguno de los PUUID configurados; el rival se llama "Rival".
  * La clave nunca se guarda en el código: se introduce en Ajustes o con RIOT_API_KEY.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable, Optional

from ..maps import MapCatalog
from ..models import GameRecord, KillRec, MatchRef, PlayerStat, RoundRec, Team
from .base import DataSource, SourceUnavailable
from .common import fill_attackers, ms_to_iso

RIVAL = "Rival"


class RiotAPIError(Exception):
    pass


class RiotClient:
    def __init__(self, api_key: str, region: str = "eu", session=None, max_retries: int = 4):
        import requests

        self.key = api_key
        self.region = region
        self.max_retries = max_retries
        self.session = session or requests.Session()

    def _get(self, path: str):
        url = f"https://{self.region}.api.riotgames.com{path}"
        for attempt in range(self.max_retries + 1):
            resp = self.session.get(url, headers={"X-Riot-Token": self.key}, timeout=20)
            code = resp.status_code
            if code == 200:
                return resp.json()
            if code == 404:
                return None
            if code == 429:
                time.sleep(min(float(resp.headers.get("Retry-After", 2)) + 0.5, 60))
                continue
            if code in (401, 403):
                raise RiotAPIError(
                    f"Riot rechazó la clave (HTTP {code}). La API de VALORANT requiere una "
                    "clave de producción aprobada."
                )
            if code >= 500:
                time.sleep(2 ** attempt)
                continue
            raise RiotAPIError(f"HTTP {code} en {path}")
        raise RiotAPIError(f"Demasiados reintentos en {path}")

    def matchlist(self, puuid: str) -> list[dict]:
        data = self._get(f"/val/match/v1/matchlists/by-puuid/{puuid}")
        return (data or {}).get("history", [])

    def match(self, match_id: str) -> Optional[dict]:
        return self._get(f"/val/match/v1/matches/{match_id}")


# --------------------------------------------------------------------------- parseo
_WIN_TYPES = {"elimination": "elimination", "detonate": "detonate", "defuse": "defuse"}


def _loc(d: Optional[dict]) -> tuple[Optional[float], Optional[float]]:
    if not d or d.get("x") is None:
        return None, None
    return float(d["x"]), float(d["y"])


def parse_match(
    dto: dict, team: Optional[Team] = None, catalog: Optional[MapCatalog] = None,
    source: str = "riot",
) -> GameRecord:
    """Convierte un MatchDto de val-match-v1 en un GameRecord."""
    info = dto["matchInfo"]
    players = dto.get("players", [])
    puuid_info = {p["puuid"]: p for p in players}

    # --- nombres de equipo
    side_name = {"Blue": "Blue", "Red": "Red"}
    mine = set(team.riot_puuids) if team else set()
    my_side = next((p["teamId"] for p in players if p["puuid"] in mine), None)
    if team and my_side:
        for s in side_name:
            side_name[s] = team.name if s == my_side else RIVAL

    def pname(p: dict) -> str:
        return p.get("gameName") or p.get("puuid", "")[:8]

    # --- marcador
    teams_dto = {t["teamId"]: t for t in dto.get("teams", [])}
    sc = {s: int(teams_dto.get(s, {}).get("roundsWon", 0)) for s in ("Blue", "Red")}
    t1, t2 = side_name["Blue"], side_name["Red"]

    map_raw = info.get("mapId", "")
    map_name = (catalog or MapCatalog(None)).resolve_name(map_raw)  # sin catálogo: nombres internos

    # --- rondas
    rounds: list[RoundRec] = []
    kills: list[KillRec] = []
    damage: dict[str, int] = {}
    shots: dict[str, list[int]] = {}  # puuid -> [headshots, total]

    def agent(puuid: str) -> str:
        cid = puuid_info.get(puuid, {}).get("characterId", "")
        return catalog.agent_name(cid) if catalog else cid

    for r in dto.get("roundResults", []):
        num = int(r["roundNum"]) + 1  # la API numera desde 0
        winner = side_name.get(r.get("winningTeam", ""), r.get("winningTeam", ""))
        res = (r.get("roundResult") or "").lower()
        wtype = next((v for k, v in _WIN_TYPES.items() if k in res), "other")
        planter = r.get("bombPlanter")
        attacker = None
        if planter and planter in puuid_info:
            attacker = side_name[puuid_info[planter]["teamId"]]
        px, py = _loc(r.get("plantLocation"))
        site = r.get("plantSite") or None
        rounds.append(RoundRec(
            round_num=num, winner=winner, win_type=wtype, attacker=attacker,
            plant_site=site if planter else None,
            plant_ms=r.get("plantRoundTime") if planter else None,
            plant_x=px if planter else None, plant_y=py if planter else None,
            planter=pname(puuid_info[planter]) if planter in puuid_info else None,
            defuse_ms=r.get("defuseRoundTime") or None,
        ))
        for ps in r.get("playerStats", []):
            for d in ps.get("damage", []) or []:
                damage[ps["puuid"]] = damage.get(ps["puuid"], 0) + int(d.get("damage", 0))
                s = shots.setdefault(ps["puuid"], [0, 0])
                s[0] += int(d.get("headshots", 0))
                s[1] += int(d.get("headshots", 0)) + int(d.get("bodyshots", 0)) + int(d.get("legshots", 0))
            for k in ps.get("kills", []) or []:
                kp, vp = k.get("killer"), k.get("victim")
                if kp not in puuid_info or vp not in puuid_info:
                    continue
                kx = ky = None
                for pl in k.get("playerLocations", []) or []:
                    if pl.get("puuid") == kp:
                        kx, ky = _loc(pl.get("location"))
                        break
                vx, vy = _loc(k.get("victimLocation"))
                kills.append(KillRec(
                    round_num=num,
                    time_ms=int(k.get("timeSinceRoundStartMillis", 0)),
                    killer=pname(puuid_info[kp]), victim=pname(puuid_info[vp]),
                    killer_team=side_name[puuid_info[kp]["teamId"]],
                    victim_team=side_name[puuid_info[vp]["teamId"]],
                    killer_x=kx, killer_y=ky, victim_x=vx, victim_y=vy,
                    weapon=(k.get("finishingDamage") or {}).get("damageItem", "") or "",
                    killer_agent=agent(kp), victim_agent=agent(vp),
                ))

    fill_attackers(rounds, t1, t2)

    # --- estadísticas de jugador
    stats: list[PlayerStat] = []
    first = {}
    for k in sorted(kills, key=lambda k: (k.round_num, k.time_ms)):
        first.setdefault(k.round_num, k)
    fk, fd = {}, {}
    for k in first.values():
        fk[k.killer] = fk.get(k.killer, 0) + 1
        fd[k.victim] = fd.get(k.victim, 0) + 1
    for p in players:
        st = p.get("stats") or {}
        hs = shots.get(p["puuid"])
        stats.append(PlayerStat(
            player=pname(p), team=side_name[p["teamId"]], agent=agent(p["puuid"]),
            rounds=int(st.get("roundsPlayed", 0)), kills=int(st.get("kills", 0)),
            deaths=int(st.get("deaths", 0)), assists=int(st.get("assists", 0)),
            score=int(st["score"]) if st.get("score") is not None else None,
            damage=damage.get(p["puuid"]),
            hs_pct=(100.0 * hs[0] / hs[1]) if hs and hs[1] else None,
            first_kills=fk.get(pname(p), 0), first_deaths=fd.get(pname(p), 0),
        ))

    return GameRecord(
        source=source, ext_id=info["matchId"], match_ext_id=info["matchId"],
        map_name=map_name, played_at=ms_to_iso(info.get("gameStartMillis")),
        team1=t1, team2=t2, score1=sc["Blue"], score2=sc["Red"],
        event=info.get("provisioningFlowId", "") or "", stage=info.get("queueId", "") or "",
        coord_space="riot", rounds=rounds, kills=kills, players=stats,
    )


# --------------------------------------------------------------------------- fuente
class RiotSource(DataSource):
    name = "riot"
    label = "API oficial de Riot"

    def __init__(self, api_key: str, region: str = "eu", catalog: Optional[MapCatalog] = None):
        self.api_key = api_key
        self.region = region
        self.catalog = catalog
        self._client: Optional[RiotClient] = None

    def check(self, team: Team) -> None:
        if not self.api_key:
            raise SourceUnavailable("Falta la clave de la API de Riot (Ajustes o RIOT_API_KEY).")
        if not team.riot_puuids:
            raise SourceUnavailable(
                f"{team.name} no tiene PUUID de jugadores configurados para la API de Riot."
            )

    @property
    def client(self) -> RiotClient:
        if self._client is None:
            self._client = RiotClient(self.api_key, self.region)
        return self._client

    def discover(self, team: Team, since: Optional[datetime]) -> list[MatchRef]:
        refs: dict[str, MatchRef] = {}
        for puuid in team.riot_puuids:
            for h in self.client.matchlist(puuid):
                ms = h.get("gameStartTimeMillis")
                if since and ms and datetime.fromtimestamp(ms / 1000, tz=timezone.utc) < since:
                    continue
                refs.setdefault(h["matchId"], MatchRef(
                    source=self.name, ext_id=h["matchId"], played_at=ms_to_iso(ms),
                    label=h["matchId"],
                ))
        return sorted(refs.values(), key=lambda r: r.played_at)

    def fetch(self, team: Team, ref: MatchRef,
              progress: Callable[[str], None] = lambda s: None) -> list[GameRecord]:
        dto = self.client.match(ref.ext_id)
        return [parse_match(dto, team, self.catalog)] if dto else []
