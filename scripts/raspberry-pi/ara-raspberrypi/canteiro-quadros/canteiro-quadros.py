#!/usr/bin/env python3
"""canteiro-quadros — frame-level drop monitor for the canteiro camera streams.

Runs one `ffmpeg -c copy -f framecrc -flush_packets 1` reader per RTSP stream
(video only, no decoding) and timestamps every packet as it ARRIVES. Every
INTERVAL seconds it appends one JSON line per stream:

  n          packets (frames) received in the window
  fps        n / window
  nominal    nominal frame duration (s), median dts step of the window
  perdidos   frames that never arrived: sum over dts steps > 1.5x nominal of
             round(step/nominal) - 1  (camera skipped, or a relay discarded
             them for a slow reader)
  trav_05 / trav_2   arrival gaps > 0.5 s / > 2 s (stutters seen by a viewer)
  trav_s     seconds of stutter: sum of (gap - nominal) for gaps > 0.5 s
  gap_max    largest arrival gap (s)
  quedas     reader restarts (ffmpeg exited / no packet for TIMEOUT s)
  fora_s     seconds without a running reader in the window

Run it at two hops and diff them: at the camera side (ara relay, local Wi-Fi)
and after the Starlink + Tailscale path (bnu go2rtc). Drops present on both =
camera / site Wi-Fi; drops only at the far end = the uplink path.

Optionally follows `docker logs -f` of containers (--logs) and counts lines
matching DISCARD/CLOSE patterns per window ("reader is too slow" in mediamtx =
the relay dropping frames because the tunnel could not keep up).

Read-only: it is just one more reader of streams that are already being
pulled; it never pulls a stream across the uplink by itself as long as the
server already has the producer up.

stdlib only. Output: <out>/quadros-YYYY-MM.jsonl (local time in "ts").
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime

LOCK = threading.Lock()

# The two hops. Same lens labels on both so the report can diff them.
PRESETS = {
    # camera side: the canteiro-relay (mediamtx) on ara-raspberrypi2, fed over the site Wi-Fi
    "ara": {
        "base": "rtsp://127.0.0.1:8554/",
        "streams": "pt=canteiro,fixa=canteiro-alt,pt_sub=canteiro-sub,fixa_sub=canteiro-alt-sub,"
                   "pt2=canteiro2,fixa2=canteiro2-alt,pt2_sub=canteiro2-sub,fixa2_sub=canteiro2-alt-sub",
        "logs": "canteiro-relay",
    },
    # far side: go2rtc on bnu-raspberrypi, fed from the relay over Starlink + Tailscale
    "bnu": {
        "base": "rtsp://127.0.0.1:8554/",
        "streams": "pt=canteiro,fixa=canteiro_fixa,pt_sub=canteiro_sub,fixa_sub=canteiro_fixa_sub,"
                   "pt2=canteiro2_pt,fixa2=canteiro2_fixa,pt2_sub=canteiro2_pt_sub,fixa2_sub=canteiro2_fixa_sub",
        "logs": "go2rtc",
    },
}


class Stream:
    def __init__(self, name, url):
        self.name = name
        self.url = url
        self.reset()
        self.last_arrival = None   # monotonic of last packet (persists)
        self.last_dts = None
        self.tb = None
        self.running = False
        self.down_since = time.monotonic()
        self.total_quedas = 0

    def reset(self):
        self.n = 0
        self.steps = []           # dts steps (s)
        self.gaps = []            # arrival gaps (s)
        self.ev = []              # [epoch_end, gap] for gaps > 1 s (simultaneity across streams)
        self.quedas = 0
        self.fora_s = 0.0


def reader(st: Stream, timeout: float):
    hdr = re.compile(r"^#tb 0: (\d+)/(\d+)")
    while True:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
               "-rtsp_transport", "tcp", "-timeout", str(int(timeout * 1e6)),
               "-analyzeduration", "1000000", "-probesize", "1000000",
               "-i", st.url, "-map", "0:v:0", "-c", "copy",
               "-f", "framecrc", "-flush_packets", "1", "pipe:1"]
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, bufsize=1)
        except Exception as e:  # noqa: BLE001
            print(f"{st.name}: spawn failed {e}", file=sys.stderr)
            time.sleep(5)
            continue
        first = True
        for line in p.stdout:
            now = time.monotonic()
            if line.startswith("#"):
                m = hdr.match(line)
                if m:
                    st.tb = int(m.group(1)) / int(m.group(2))
                continue
            parts = line.split(",")
            if len(parts) < 3 or st.tb is None:
                continue
            try:
                dts = int(parts[1])
            except ValueError:
                continue
            with LOCK:
                if first:
                    first = False
                    if not st.running:
                        st.fora_s += now - st.down_since
                    st.running = True
                    st.last_arrival = now
                    st.last_dts = dts
                    st.n += 1
                    continue
                st.n += 1
                g = now - st.last_arrival
                st.gaps.append(g)
                if g > 1.0:
                    st.ev.append([round(time.time(), 1), round(g, 2)])
                st.steps.append((dts - st.last_dts) * st.tb)
                st.last_arrival = now
                st.last_dts = dts
        p.wait()
        with LOCK:
            if st.running:
                st.running = False
                st.down_since = time.monotonic()
            st.quedas += 1
            st.total_quedas += 1
            st.last_dts = None
        time.sleep(2)


class LogFollow:
    def __init__(self, container, patterns):
        self.container = container
        self.patterns = patterns   # name -> compiled regex
        self.counts = {k: 0 for k in patterns}
        self.samples = []

    def reset(self):
        self.counts = {k: 0 for k in self.patterns}
        self.samples = []


def follow(lf: LogFollow):
    while True:
        try:
            p = subprocess.Popen(["docker", "logs", "-f", "--tail", "0", lf.container],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors="replace", bufsize=1)
            for line in p.stdout:
                for k, rx in lf.patterns.items():
                    if rx.search(line):
                        with LOCK:
                            lf.counts[k] += 1
                            if len(lf.samples) < 4:
                                lf.samples.append(line.strip()[:220])
                        break
            p.wait()
        except Exception as e:  # noqa: BLE001
            print(f"log {lf.container}: {e}", file=sys.stderr)
        time.sleep(5)


def summarize(st: Stream, now: float, window: float):
    steps = [s for s in st.steps if s > 0]
    # cameras stamp jittery dts (e.g. 4000/8000 ticks alternating at 15 fps):
    # the nominal step is the trimmed MEAN, not the median
    nominal = None
    if steps:
        srt = sorted(steps)
        lo, hi = int(0.1 * len(srt)), max(int(0.9 * len(srt)), 1)
        core = srt[lo:hi] or srt
        nominal = sum(core) / len(core)
    perdidos = 0
    if nominal:
        for s in steps:
            if s > 2.0 * nominal:
                perdidos += max(0, round(s / nominal) - 1)
    gaps = st.gaps
    trav = [g for g in gaps if g > 0.5]
    fora = st.fora_s
    if not st.running:
        fora += now - st.down_since
        st.down_since = now
    # open gap (connected, no packet yet): reported apart so a long freeze shows
    # in the window it happens; counted in trav_* only when the packet arrives
    aberto = 0.0
    if st.running and st.last_arrival is not None:
        aberto = now - st.last_arrival
    return {
        "aberto_s": round(aberto, 1) if aberto > 2.0 else 0,
        "n": st.n,
        "fps": round(st.n / window, 2),
        "nominal": round(nominal, 4) if nominal else None,
        "perdidos": perdidos,
        "trav_05": sum(1 for g in trav if g > 0.5),
        "trav_1": sum(1 for g in trav if g > 1.0),
        "trav_2": sum(1 for g in trav if g > 2.0),
        "trav_s": round(sum(g - (nominal or 0) for g in trav), 2),
        "gap_max": round(max(trav + gaps, default=0.0), 2),
        "ev": st.ev,
        "quedas": st.quedas,
        "fora_s": round(min(fora, window), 1),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hop", required=True, help="label; ara | bnu also select a preset")
    ap.add_argument("--base", help="rtsp base, e.g. rtsp://127.0.0.1:8554/")
    ap.add_argument("--streams", help="comma list label=path (path appended to --base)")
    ap.add_argument("--logs", help="comma list of containers to follow")
    ap.add_argument("--out", default=os.environ.get("STATE_DIRECTORY", "/var/lib/canteiro-quadros"))
    ap.add_argument("--interval", type=float, default=60.0)
    ap.add_argument("--timeout", type=float, default=10.0)
    a = ap.parse_args()
    pre = PRESETS.get(a.hop, {})
    a.base = a.base or pre.get("base")
    a.streams = a.streams or pre.get("streams")
    a.logs = a.logs if a.logs is not None else pre.get("logs", "")
    if not a.base or not a.streams:
        ap.error("--base/--streams required for a hop without preset")

    os.makedirs(a.out, exist_ok=True)
    streams = []
    for item in a.streams.split(","):
        label, path = item.split("=", 1)
        streams.append(Stream(label.strip(), a.base + path.strip()))
    for st in streams:
        threading.Thread(target=reader, args=(st, a.timeout), daemon=True).start()

    pats = {
        "descartes": re.compile(r"too slow|discard", re.I),
        # reader/producer sessions only (mediamtx "[session x] destroyed", go2rtc errors);
        # bare "[conn ...] closed: EOF" is the 15 s TCP probe from Blumenau
        "fechou": re.compile(r"session .*(closed|destroyed)|i/o timeout|reset by peer|"
                             r"broken pipe|\bERR\b|error", re.I),
    }
    follows = []
    for c in filter(None, (x.strip() for x in a.logs.split(","))):
        lf = LogFollow(c, pats)
        follows.append(lf)
        threading.Thread(target=follow, args=(lf,), daemon=True).start()

    t0 = time.monotonic()
    nxt = t0 + a.interval
    while True:
        time.sleep(max(0.0, nxt - time.monotonic()))
        now = time.monotonic()
        window = now - (nxt - a.interval)
        nxt += a.interval
        rec = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"),
               "hop": a.hop, "janela_s": round(window, 1), "streams": {}, "logs": {}}
        with LOCK:
            for st in streams:
                rec["streams"][st.name] = summarize(st, now, window)
                st.reset()
            for lf in follows:
                rec["logs"][lf.container] = dict(lf.counts, amostras=lf.samples)
                lf.reset()
        fn = os.path.join(a.out, f"quadros-{datetime.now():%Y-%m}.jsonl")
        with open(fn, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
