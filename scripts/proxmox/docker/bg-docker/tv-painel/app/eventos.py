"""'Últimos Eventos' feed: the latest Frigate events of the bnu house (left column) and
of the ARA canteiro (right column), with Frigate's own preview GIFs.

Every --loop seconds it asks the bnu Frigate API (tailnet, no auth) for the last events
of each camera group, downloads the preview GIF of any new one and writes
<dir>/eventos.json = {"bnu": [{id, t, label, gif}], "ara": [...]} atomically.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo(os.environ.get("TZ", "America/Sao_Paulo"))
FRIGATE = os.environ.get("FRIGATE_URL", "http://bnu-frigate:5000")
GROUPS = {
    "bnu": os.environ.get("EVENT_CAMERAS_BNU", "frente_principal,frente_pedestres,frente_overview,frente_garagem,"
                          "lateral_direita,lateral_esquerda,fundos_overview,frente_campainha"),
    "ara": os.environ.get("EVENT_CAMERAS_ARA", "canteiro,canteiro_fixa,canteiro2_pt,canteiro2_fixa"),
}
PER_SIDE = 2


def pick(events: list[dict], n: int) -> list[dict]:
    """Newest first, skipping a second event of the same camera within 60 s (one person = one tile)."""
    out: list[dict] = []
    for e in events:
        if out and out[-1]["camera"] == e["camera"] and abs(out[-1]["start_time"] - e["start_time"]) < 60:
            continue
        out.append(e)
        if len(out) == n:
            break
    return out


def once(d: str) -> None:
    feed: dict[str, list] = {}
    keep: set[str] = set()
    for side, cams in GROUPS.items():
        r = requests.get(f"{FRIGATE}/api/events", params={"cameras": cams, "limit": 10}, timeout=15)
        r.raise_for_status()
        items = []
        for e in pick(r.json(), PER_SIDE):
            gif = os.path.join(d, f"{e['id']}.gif")
            if not os.path.exists(gif):
                g = requests.get(f"{FRIGATE}/api/events/{e['id']}/preview.gif", timeout=30)
                if g.ok and g.content[:3] == b"GIF":
                    with open(gif + ".tmp", "wb") as f:
                        f.write(g.content)
                    os.replace(gif + ".tmp", gif)
                else:   # no preview (old event): fall back to the snapshot
                    s = requests.get(f"{FRIGATE}/api/events/{e['id']}/thumbnail.jpg", timeout=15)
                    gif = os.path.join(d, f"{e['id']}.jpg")
                    if s.ok:
                        with open(gif, "wb") as f:
                            f.write(s.content)
            keep.add(os.path.basename(gif))
            items.append({"id": e["id"], "label": e["label"], "camera": e["camera"],
                          "t": dt.datetime.fromtimestamp(e["start_time"], TZ).strftime("%H:%M"),
                          "gif": gif if os.path.exists(gif) else None})
        feed[side] = items
    tmp = os.path.join(d, "eventos.json.tmp")
    with open(tmp, "w") as f:
        json.dump(feed, f)
    os.replace(tmp, os.path.join(d, "eventos.json"))
    for name in os.listdir(d):   # drop GIFs no longer shown
        if name.endswith((".gif", ".jpg")) and name not in keep:
            os.remove(os.path.join(d, name))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="/tmp/tv-painel/eventos")
    ap.add_argument("--loop", type=float, default=0)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    while True:
        try:
            once(a.dir)
        except Exception as e:
            print(f"eventos: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        if not a.loop:
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
