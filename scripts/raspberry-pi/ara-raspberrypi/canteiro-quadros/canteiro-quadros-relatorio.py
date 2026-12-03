#!/usr/bin/env python3
"""Antes x depois for canteiro-quadros.

usage: canteiro-quadros-relatorio.py --corte 2026-12-01T15:40 [--desde ...] [--ate ...]
          quadros-ara.jsonl quadros-bnu.jsonl [--antena amostras.jsonl] [--mosaico eventos.jsonl]

Per period (antes / depois of --corte, local time), per hop, per stream:
minutes, fps, frames lost per hour, stutters > 0.5 s and > 2 s per hour,
% of time stuttering, reader restarts, relay discards per hour.
"""
import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime


def ts(s):
    return datetime.fromisoformat(s).replace(tzinfo=None)


def load(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def periodo(t, corte, desde, ate):
    if (desde and t < desde) or (ate and t >= ate):
        return None
    return "antes" if t < corte else "depois"


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--corte", required=True)
    ap.add_argument("--desde")
    ap.add_argument("--ate")
    ap.add_argument("--antena")
    ap.add_argument("--mosaico")
    a = ap.parse_args()
    corte = ts(a.corte)
    desde = ts(a.desde) if a.desde else None
    ate = ts(a.ate) if a.ate else None

    agg = defaultdict(lambda: defaultdict(float))   # (per, hop, stream) -> sums
    logs = defaultdict(lambda: defaultdict(float))  # (per, hop, container)
    for fn in a.files:
        for r in load(fn):
            per = periodo(ts(r["ts"]), corte, desde, ate)
            if not per:
                continue
            w = r.get("janela_s", 60) / 60.0
            for name, s in r["streams"].items():
                g = agg[(per, r["hop"], name)]
                g["min"] += w
                g["n"] += s["n"]
                g["perdidos"] += s["perdidos"]
                g["trav_05"] += s["trav_05"]
                g["trav_2"] += s["trav_2"]
                g["trav_s"] += s["trav_s"]
                g["quedas"] += s["quedas"]
                g["fora_s"] += s["fora_s"]
                g["gap_max"] = max(g["gap_max"], s["gap_max"])
            for c, d in r.get("logs", {}).items():
                L = logs[(per, r["hop"], c)]
                L["min"] += w
                L["descartes"] += d.get("descartes", 0)
                L["fechou"] += d.get("fechou", 0)

    # simultaneity: stutters > 1 s that end within 1.5 s of each other on several streams.
    # >= 6 of the 8 streams (both cameras) at once cannot be one camera: at bnu it is the
    # uplink path (Starlink + Tailscale), at ara the Pi / relay / site Wi-Fi.
    evs = defaultdict(list)    # (per, hop) -> [(t_end, gap, stream)]
    mins = defaultdict(float)  # (per, hop) -> minutes
    for fn in a.files:
        for r in load(fn):
            per = periodo(ts(r["ts"]), corte, desde, ate)
            if not per:
                continue
            mins[(per, r["hop"])] += r.get("janela_s", 60) / 60.0
            for name, s in r["streams"].items():
                for t, g in s.get("ev", []):
                    evs[(per, r["hop"])].append((t, g, name))
    clus = {}
    for k, lst in evs.items():
        lst.sort()
        groups, cur = [], []
        for e in lst:
            if cur and e[0] - cur[-1][0] > 1.5:
                groups.append(cur)
                cur = []
            cur.append(e)
        if cur:
            groups.append(cur)
        clus[k] = groups

    for per in ("antes", "depois"):
        rows = sorted(k for k in agg if k[0] == per)
        if not rows:
            continue
        print(f"\n=== {per.upper()} ===")
        print(f"{'hop':4} {'stream':10} {'min':>5} {'fps':>6} {'perd/h':>7} "
              f"{'>0,5s/h':>8} {'>2s/h':>6} {'%trav':>6} {'gapmax':>7} {'quedas':>6} {'fora_s':>7}")
        for k in rows:
            g = agg[k]
            h = g["min"] / 60.0 or 1e-9
            print(f"{k[1]:4} {k[2]:10} {g['min']:5.0f} {g['n'] / (g['min'] * 60):6.2f} "
                  f"{g['perdidos'] / h:7.1f} {g['trav_05'] / h:8.1f} {g['trav_2'] / h:6.1f} "
                  f"{100 * g['trav_s'] / (g['min'] * 60):6.2f} {g['gap_max']:7.1f} "
                  f"{g['quedas']:6.0f} {g['fora_s']:7.0f}")
        for k in sorted(x for x in logs if x[0] == per):
            L = logs[k]
            h = L["min"] / 60.0 or 1e-9
            print(f"logs {k[1]}:{k[2]}  descartes/h {L['descartes'] / h:.1f}  "
                  f"fechou/h {L['fechou'] / h:.1f}")
        for hop in ("ara", "bnu"):
            groups = clus.get((per, hop), [])
            h = mins.get((per, hop), 0) / 60.0
            if not h:
                continue
            todas = [g for g in groups if len({e[2] for e in g}) >= 6]
            dur = sorted(max(e[1] for e in g) for g in todas)
            soltas = [g for g in groups if len({e[2] for e in g}) <= 2]
            med = dur[len(dur) // 2] if dur else 0
            print(f"travadas simultâneas {hop}: >=6 streams {len(todas) / h:.1f}/h "
                  f"(duração mediana {med:.1f} s, máx {max(dur, default=0):.1f} s, "
                  f">2 s {sum(1 for d in dur if d > 2) / h:.1f}/h); "
                  f"isoladas (1-2 streams) {len(soltas) / h:.1f}/h")

    if a.antena:
        acc = defaultdict(lambda: defaultdict(list))
        for r in load(a.antena):
            per = periodo(ts(r["ts"]), corte, desde, ate)
            an = r.get("antena") or {}
            if not per or not an:
                continue
            for f in ("up_Mbps", "down_Mbps", "lat_ms", "perda", "perda_max", "s_sem_link"):
                if an.get(f) is not None:
                    acc[per][f].append(an[f])
            for p, d in (r.get("paths") or {}).items():
                acc[per]["min_kBs<60:" + p].append(1 if (d.get("min") or 0) < 60 else 0)
        print("\n=== ANTENA (canteiro-relay-vigia, 1/min) ===")
        for per in ("antes", "depois"):
            d = acc.get(per)
            if not d:
                continue
            up = d["up_Mbps"]
            print(f"{per}: {len(up)} min  up med {statistics.median(up):.1f} p95 "
                  f"{sorted(up)[int(.95 * (len(up) - 1))]:.1f} Mbps  lat med "
                  f"{statistics.median(d['lat_ms']):.0f} ms  perda média "
                  f"{100 * statistics.mean(d['perda']):.2f} %  s_sem_link {sum(d['s_sem_link']):.0f}")
            fonte = {k.split(':', 1)[1]: sum(v) for k, v in d.items() if k.startswith('min_kBs')}
            print(f"   minutos com a câmera parando na FONTE (entrada do relay < 60 kB/s): {fonte}")

    if a.mosaico:
        c = defaultdict(lambda: defaultdict(int))
        for r in load(a.mosaico):
            t = r.get("ts", "")[:19]
            per = periodo(ts(t), corte, desde, ate) if t else None
            if per and r.get("ev") == "principal_parou":
                c[per][r.get("lente")] += 1
        print("\n=== MOSAICO (principal_parou por lente) ===")
        for per in ("antes", "depois"):
            print(per, dict(c.get(per, {})))


if __name__ == "__main__":
    main()
