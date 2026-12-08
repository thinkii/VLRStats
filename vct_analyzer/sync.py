"""Sincronización incremental de un equipo desde todas las fuentes activas."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from .config import Settings
from .db import Database
from .maps import MapCatalog
from .models import Team
from .window import PER_MAP
from .sources.base import DataSource, SourceUnavailable
from .sources.riot import RiotSource
from .sources.vlr import VLRSource


@dataclass
class SyncReport:
    added: int = 0
    replaced: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.replaced)

    def summary(self) -> str:
        s = f"{self.added} nuevos, {self.replaced} actualizados, {self.skipped} duplicados omitidos"
        if self.errors:
            s += f", {len(self.errors)} errores"
        return s


def build_sources(settings: Settings, catalog: Optional[MapCatalog]) -> list[DataSource]:
    out: list[DataSource] = []
    if settings.use_riot:
        out.append(RiotSource(settings.effective_riot_key(), settings.riot_region, catalog))
    if settings.use_vlr:
        out.append(VLRSource())
    return out


WORKERS = 4  # descargas simultáneas a VLR (pocas, para no saturarlo)


def _retry(fn, tries: int = 3, wait: float = 1.5):
    """Reintenta ante fallos pasajeros de red; si sigue fallando, propaga el error real."""
    for i in range(tries):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(wait * (i + 1))


def _needed_games(db: Database, team: Team, src: DataSource, cands: list[dict]) -> list[dict]:
    """De los mapas candidatos, solo los que acabarán dentro de la ventana de análisis (los
    últimos PER_MAP de cada mapa) y aún no están guardados. Se calcula con los mapas ya
    guardados + los candidatos, con el mismo orden que usa el análisis, así que no se pierde
    ningún mapa que luego se vaya a mostrar."""
    import pandas as pd

    from .analytics.dataset import build_dataset

    have = build_dataset(db, team, None, windowed=False).games
    have = have[have["source"] == src.name] if not have.empty else have
    if not have.empty:  # el análisis no trae el id externo: se cruza con la tabla de mapas
        have = have.merge(db.games_df()[["game_id", "ext_id"]], on="game_id", how="left")
    stored_ids = set(have["ext_id"].astype(str)) if not have.empty else set()
    rows = [{"map": r["map_name"], "played_at": r["played_at"], "order": r["game_index"],
             "ext_id": str(r["ext_id"]), "new": False} for _, r in have.iterrows()]
    for c in cands:
        if c["ext_id"] not in stored_ids:
            rows.append({**c, "new": True})
    if not rows:
        return []
    df = pd.DataFrame(rows)
    df["order"] = pd.to_numeric(df["order"], errors="coerce").fillna(0)
    df = df.sort_values(["played_at", "order"], ascending=False)
    top = df.groupby("map", sort=False).head(PER_MAP)
    keep = set(top[top["new"]]["ext_id"])
    return [c for c in cands if c["ext_id"] in keep]


def _sync_planned(db, team, src, refs, rep, progress, cancel) -> None:
    """VLR: 1) ficha de cada serie (1 petición) en paralelo; 2) elige solo los mapas necesarios;
    3) descarga esos mapas (3 peticiones cada uno) en paralelo."""
    cands: list[dict] = []
    ref_of: dict[str, object] = {}
    done = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(_retry, lambda r=r: src.plan_games(r)): r for r in refs}
        for f in as_completed(futs):
            if cancel():
                ex.shutdown(cancel_futures=True)
                return
            r = futs[f]
            done += 1
            try:
                for c in f.result():
                    c["match"] = r.ext_id
                    cands.append(c)
                    ref_of[c["ext_id"]] = r
            except Exception as e:  # noqa: BLE001
                msg = f"{src.label} {r.label}: {type(e).__name__}: {e}"
                rep.errors.append(msg)
                progress("  ⚠ " + msg)
            progress(f"{src.label}: leyendo series {done}/{len(refs)}")
    todo = _needed_games(db, team, src, cands)
    progress(f"{src.label}: {len(cands)} mapas en {len(refs)} partidos, {len(todo)} por descargar")
    done = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(_retry, lambda c=c: src.fetch_game(team, ref_of[c["ext_id"]], c["gid"], progress)): c
                for c in todo}
        for f in as_completed(futs):
            if cancel():
                ex.shutdown(cancel_futures=True)
                return
            c = futs[f]
            done += 1
            try:
                g = f.result()
                if g is not None:
                    rep.__dict__[db.add_game(g)] += 1  # solo este hilo escribe en la base de datos
                progress(f"{src.label}: descargado {done}/{len(todo)} — {c['map']}")
            except Exception as e:  # noqa: BLE001
                msg = f"{src.label} {c['map']} ({c['ext_id']}): {type(e).__name__}: {e}"
                rep.errors.append(msg)
                progress("  ⚠ " + msg)


def sync_team(
    db: Database, team: Team, sources: list[DataSource],
    progress: Callable[[str], None] = lambda s: None,
    cancel: Callable[[], bool] = lambda: False, full: bool = False,
) -> SyncReport:
    """Descarga los partidos nuevos del equipo.

    Es incremental: solo pide partidos posteriores a la última sincronización correcta
    (con 2 días de margen) y se salta los que ya están guardados.
    """
    rep = SyncReport()
    VLRSource._sampled = False
    for src in sources:
        if cancel():
            break
        try:
            src.check(team)
        except SourceUnavailable as e:
            rep.notes.append(f"{src.label}: omitida — {e}")
            progress(f"{src.label}: omitida — {e}")
            continue
        try:
            since = None
            if not full and team.id is not None:
                last, status = db.get_sync_state(team.id, src.name)
                if last and status == "ok":
                    since = datetime.fromisoformat(last) - timedelta(days=2)
            progress(f"{src.label}: buscando partidos de {team.name}…")
            refs = src.discover(team, since)
            if hasattr(src, "plan_games"):
                _sync_planned(db, team, src, refs, rep, progress, cancel)
                refs = []
            new = [r for r in refs if not db.has_match(src.name, r.ext_id)]
            if refs:
                progress(f"{src.label}: {len(refs)} partidos, {len(new)} nuevos")
            for i, ref in enumerate(new, start=1):
                if cancel():
                    break
                progress(f"{src.label}: descargando {i}/{len(new)} — {ref.label}")
                try:
                    for g in src.fetch(team, ref, progress):
                        rep.__dict__[db.add_game(g)] += 1
                except Exception as e:  # noqa: BLE001
                    msg = f"{src.label} {ref.label}: {type(e).__name__}: {e}"
                    rep.errors.append(msg)
                    progress("  ⚠ " + msg)
            if team.id is not None:
                db.set_sync_state(team.id, src.name, "ok" if not rep.errors else "partial")
        except SourceUnavailable as e:
            rep.notes.append(f"{src.label}: {e}")
            progress(f"{src.label}: {e}")
        except Exception as e:  # noqa: BLE001
            msg = f"{src.label}: {type(e).__name__}: {e}"
            rep.errors.append(msg)
            progress("  ⚠ " + msg)
            if team.id is not None:
                db.set_sync_state(team.id, src.name, "error")
    return rep
