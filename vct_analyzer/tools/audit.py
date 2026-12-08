"""Auditoría: imprime, directamente desde la base de datos local, las cifras de un equipo para
compararlas a mano con VLR.gg (rondas, ataque/defensa y plants por sitio con victorias).

Uso:  python -m vct_analyzer.tools.audit "Team Vitality" [Mapa] [rondas]

Con «rondas» imprime una línea por ronda (bando, ganador, cómo se ganó, sitio y hora del plant)
para compararla ronda a ronda con la línea de tiempo del partido en VLR.gg.
"""
from __future__ import annotations

import sys

from ..analytics import build_dataset
from ..config import cache_dir, db_path
from ..db import Database
from ..maps import MapCatalog
from ..validate import validate_game


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f}%" if b else "—"


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        return
    db = Database(db_path())
    team = db.get_team(sys.argv[1])
    if not team:
        print("Equipos guardados:", ", ".join(t.name for t in db.list_teams()))
        return
    args = [a for a in sys.argv[2:] if a.lower() != "rondas"]
    per_round = any(a.lower() == "rondas" for a in sys.argv[2:])
    only = args[0] if args else None
    ds = build_dataset(db, team, MapCatalog(cache_dir()))
    if ds.empty:
        print("Sin partidos.")
        return
    maps = [only] if only else ds.maps()
    for m in maps:
        sub = ds.filter(map_name=m)
        if sub.empty:
            continue
        print(f"\n=== {m}: {len(sub.games)} mapas ===")
        for _, g in sub.games.sort_values("played_at").iterrows():
            r = sub.rounds[sub.rounds["game_id"] == g["game_id"]]
            wins = int(r["me_won"].sum())
            flag = "" if (len(r), wins) == (g["me_score"] + g["opp_score"], g["me_score"]) else "   <-- NO CUADRA con el marcador"
            print(f"  {str(g['played_at'])[:10]}  vs {g['opp']:<22} {g['me_score']}-{g['opp_score']}  "
                  f"rondas leídas {len(r)}, ganadas {wins}{flag}")
        if per_round:
            names = {"detonate": "bomba explota", "defuse": "bomba desactivada", "elimination": "eliminación", "time": "tiempo"}
            for gid, gg in sub.rounds.groupby("game_id", sort=False):
                gm = sub.games[sub.games["game_id"] == gid].iloc[0]
                print(f"\n  --- {str(gm['played_at'])[:10]} vs {gm['opp']} ({gm['me_score']}-{gm['opp_score']}) ---")
                print("  ronda | bando equipo | ganador          | cómo           | plant (sitio, segundo)")
                for x in gg.sort_values("round_num").itertuples():
                    side = {"atk": "ataca", "def": "defiende"}.get(x.me_side, "¿?")
                    pl = f"{x.plant_site} a los {x.plant_ms / 1000:.0f} s" if x.planted and x.plant_ms == x.plant_ms else (x.plant_site or "—")
                    print(f"  {x.round_num:>5} | {side:<12} | {'EQUIPO' if x.me_won else 'rival':<16} | "
                          f"{names.get(x.win_type, x.win_type):<14} | {pl}")
        r = sub.rounds
        a, d = r[r["me_side"] == "atk"], r[r["me_side"] == "def"]
        print(f"  TOTAL rondas: {int(r['me_won'].sum())} de {len(r)} ({_pct(int(r['me_won'].sum()), len(r))})")
        print(f"  ATAQUE:  {int(a['me_won'].sum())} de {len(a)} ({_pct(int(a['me_won'].sum()), len(a))})")
        print(f"  DEFENSA: {int(d['me_won'].sum())} de {len(d)} ({_pct(int(d['me_won'].sum()), len(d))})")
        print(f"  Sin bando conocido: {int(r['me_side'].isna().sum())} rondas")
        for title, part, who in (("ATAQUE — planta el equipo", a, "gana"), ("DEFENSA — planta el rival", d, "gana")):
            print(f"  {title}:")
            for site in ("A", "B", "C"):
                x = part[part["plant_site"] == site]
                if len(x):
                    w = int(x["me_won"].sum())
                    print(f"     Sitio {site}: {len(x)} plants, el equipo gana {w} ({_pct(w, len(x))}), pierde {len(x) - w}")
            print(f"     Rondas sin plant (no se muestran en la app): {int((~part['planted']).sum())}")
    print("\nCompara 'ATAQUE' y 'DEFENSA' con la fila del mapa en VLR (número de rondas y victorias).")


if __name__ == "__main__":
    main()
