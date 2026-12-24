"""tv-painel V2 — "parede de câmeras": all 12 cameras of the bnu Frigate (8 BNU + 4 ARA canteiro)
in a 4x3 wall under a one-line header (hall temperature + trend, AC status, lá fora, registro de
água, boiler BNU, clock, radio). Every 30 s: 20 s AO VIVO, then 10 s REPLAY, where each tile whose
camera had a detection in the last 24 h plays that event's clip at 2x speed (20 s of clip in 10 s);
tiles without one stay live. Same container, encoder and radio as V1 (compositor.py); go2rtc stream
`tv_parede`, started on demand. Eduardo 24/12/2026.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import signal
import subprocess
import sys
import threading
import time

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compositor as C  # noqa: E402  (Feed, spawn, log, pill, encoder, fonts, colours)
import painel as P  # noqa: E402      (collect(): InfluxDB + boiler + valve)
from logic import ago, band_color_key, comma, phase, slope_per_hour, trend_arrow, TREND_WINDOW_MIN  # noqa: E402

W, H, FPS = C.W, C.H, C.FPS
HB, G, COLS, ROWS = 120, 6, 4, 3
TW = (W - G * (COLS + 1)) // COLS
TH = (H - HB - G * ROWS) // ROWS
LIVE_S = float(os.environ.get("WALL_LIVE_S", "20"))
REPLAY_S = float(os.environ.get("WALL_REPLAY_S", "10"))
EVENT_MAX_AGE = 24 * 3600
RECENT = 10 * 60                     # live phase: amber border on a detection younger than this
FRIGATE = os.environ.get("FRIGATE_URL", "http://bnu-frigate:5000")
CAMS = [  # (site, Frigate camera = event source, go2rtc stream to watch live, label)
    ("BNU", "frente_principal", "frente_principal", "frente principal"),
    ("BNU", "frente_overview", "frente_overview", "frente"),
    ("BNU", "frente_pedestres", "frente_pedestres", "pedestres"),
    ("BNU", "frente_garagem", "frente_garagem", "garagem"),
    ("BNU", "lateral_direita", "lateral_direita", "lateral direita"),
    ("BNU", "lateral_esquerda", "lateral_esquerda", "lateral esquerda"),
    ("BNU", "fundos_overview", "fundos_overview", "fundos"),
    ("BNU", "frente_campainha", "frente_campainha", "campainha"),
    ("ARA", "canteiro_fixa", "canteiro_fixa_sub", "canteiro 1"),
    ("ARA", "canteiro", "canteiro_sub", "canteiro 1 PT"),
    ("ARA", "canteiro2_fixa", "canteiro2_fixa_sub", "canteiro 2"),
    ("ARA", "canteiro2_pt", "canteiro2_pt_sub", "canteiro 2 PT"),
]
BG, BOX, FG, MUTED, RED, AMBER = C.BG, C.BOX, C.FG, C.MUTED, C.RED, C.AMBER
ORANGE = (255, 138, 61); BLUE = (74, 156, 255); GREEN = (27, 175, 122); PURPLE = (180, 140, 255)
BOILER = (255, 107, 91); VALVE_RED = (196, 45, 45); COOL = (42, 120, 214); HEAT = (235, 104, 52)
_F = C._FONTS
fb = lambda n: ImageFont.truetype(os.path.join(_F, "DejaVuSans-Bold.ttf"), n)  # noqa: E731
fr = lambda n: ImageFont.truetype(os.path.join(_F, "DejaVuSans.ttf"), n)  # noqa: E731
FB15, FB17, FB19, FB30, FB36, FB40, FB44, FB48, FB56, FB64 = (fb(n) for n in (15, 17, 19, 30, 36, 40, 44, 48, 56, 64))
FR17, FR18, FR20 = fr(17), fr(18), fr(20)


def overlay(canvas, x, y, patch):
    """Alpha-blend an RGBA patch (rgb float, alpha float) onto the frame at (x, y)."""
    rgb, al = patch
    h, w = rgb.shape[:2]
    reg = canvas[y:y + h, x:x + w].astype(np.float32)
    canvas[y:y + h, x:x + w] = (rgb * al + reg * (1 - al)).astype(np.uint8)


def rgba_patch(w, h, draw_fn):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(im))
    a = np.asarray(im).astype(np.float32)
    return a[..., :3], a[..., 3:] / 255.0


# ------------------------------------------------------------------ header (data every 60 s)
class Header:
    def __init__(self):
        self.d, self.img, self.key = None, None, None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                self.d = P.collect(dt.datetime.now(P.TZ))
            except Exception as e:
                C.log(f"parede header: {type(e).__name__}: {e}")
            time.sleep(60)

    def image(self):
        now = dt.datetime.now(P.TZ)
        key = (id(self.d), now.strftime("%H:%M"))
        if key != self.key:
            self.key, self.img = key, self._draw(now)
        return self.img

    def _draw(self, now):
        im = Image.new("RGB", (W, HB - 10), BG); d = ImageDraw.Draw(im)
        dd = self.d
        if dd is None:
            d.text((24, 40), "carregando…", fill=MUTED, font=FR20)
        else:
            cur, lo, hi = dd["cur"], dd["lo"], dd["hi"]
            tcol = {"above": ORANGE, "below": BLUE, "in": GREEN, "none": FG}[band_color_key(cur, lo, hi)]
            rec = [p for p in dd["room"] if p[0] >= now - dt.timedelta(minutes=TREND_WINDOW_MIN)]
            arrow = {"up": ("↑", ORANGE), "down": ("↓", BLUE), "flat": ("→", MUTED), "": ("", MUTED)}[
                trend_arrow(slope_per_hour(rec))]
            d.text((24, 16), "Hall", fill=MUTED, font=FR20)
            d.text((22, 38), arrow[0], fill=arrow[1], font=FB56)
            d.text((64, 32), f"{comma(cur)}°" if cur is not None else "—", fill=tcol, font=FB64)
            st, sc = {"cool": ("Refrigerando", COOL), "heat": ("Aquecendo", HEAT), "fan_only": ("Ventilando", PURPLE),
                      "off": ("Desligado", MUTED)}.get(dd["unit_state"], (dd["unit_state"], MUTED))
            x = 330
            d.ellipse((x, 30, x + 18, 48), fill=sc); d.text((x + 28, 22), st, fill=sc, font=FB30)
            if dd["l1"] is not None:
                d.text((x + 28, 62), f"ligado {dd['l1']:.0f} % na última hora", fill=MUTED, font=FR18)
            x = 720
            d.text((x, 16), "Lá fora", fill=MUTED, font=FR20)
            d.text((x, 40), f"{comma(dd['ext'])}°" if dd["ext"] is not None else "—", fill=PURPLE, font=FB44)
            self._valve(d, 920, dd.get("valve", ""))
            b = dd.get("boiler") or {}
            x = 1266
            d.rounded_rectangle((x, 12, x + 300, 104), 12, fill=BOX)
            d.text((x + 16, 20), "Boiler BNU", fill=MUTED, font=FR18)
            d.text((x + 16, 44), f"{comma(b['cur'])}°" if b.get("cur") is not None else "—",
                   fill=BOILER if b.get("cur") is not None else MUTED, font=FB40)
            if b.get("alvo") is not None:
                d.text((x + 170, 60), f"alvo {comma(b['alvo'])}°", fill=MUTED, font=FR18)
        d.text((W - 24, 22), now.strftime("%H:%M"), fill=FG, font=FB48, anchor="ra")
        if C.AUDIO_URL:
            d.text((W - 24, 80), "♪ Antena 1" if "antena" in C.AUDIO_URL.lower() else "♪", fill=MUTED, font=FR17, anchor="ra")
        return np.asarray(im)

    @staticmethod
    def _valve(d, x, vs):
        closed = vs == "closed"
        d.rounded_rectangle((x, 12, x + 330, 104), 12, fill=VALVE_RED if closed else BOX)
        ic = {"open": GREEN, "closed": (245, 245, 245)}.get(vs, MUTED)
        px, py = x + 18, 62
        d.rounded_rectangle((px, py - 9, px + 100, py + 9), 4, fill=(150, 40, 40) if closed else (90, 98, 108))
        if vs == "open":
            d.rounded_rectangle((px + 3, py - 5, px + 97, py + 5), 3, fill=BLUE)
        d.rounded_rectangle((px + 36, py - 16, px + 64, py + 16), 4, fill=ic)
        d.rectangle((px + 48, py - 26, px + 52, py - 16), fill=ic)
        if closed:   # handle across the pipe
            d.rounded_rectangle((px + 46, py - 40, px + 54, py - 22), 3, fill=ic)
        else:        # handle along the pipe
            d.rounded_rectangle((px + 22, py - 32, px + 78, py - 24), 3, fill=ic)
        d.text((x + 136, 20), "Registro de água", fill=(255, 220, 220) if closed else MUTED, font=FR18)
        d.text((x + 136, 44), {"open": "Aberto", "closed": "FECHADO"}.get(vs, "sem sinal"),
               fill={"open": GREEN, "closed": (255, 255, 255)}.get(vs, MUTED), font=FB36)


# ------------------------------------------------------------------ last detection per camera (≤ 24 h)
class Replays:
    """Every 30 s: the latest Frigate event of each camera from the last 24 h; its clip decoded once
    into tile-size frames at 2x speed (setpts 0.5): REPLAY_S seconds at FPS."""

    def __init__(self):
        self.ev = {}      # camera -> dict(id, label, ts, frames|None)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            for _, cam, _, _ in CAMS:
                try:
                    self._one(cam)
                except Exception as e:
                    C.log(f"parede replay {cam}: {type(e).__name__}: {e}")
            time.sleep(30)

    def _one(self, cam):
        r = requests.get(f"{FRIGATE}/api/events", timeout=15,
                         params={"cameras": cam, "limit": 1, "after": int(time.time() - EVENT_MAX_AGE)})
        r.raise_for_status()
        j = r.json()
        if not j:
            self.ev.pop(cam, None); return
        e = j[0]
        if cam in self.ev and self.ev[cam]["id"] == e["id"] and self.ev[cam]["frames"] is not None:
            return
        if e.get("end_time") is None:        # still in progress: its clip is not finished
            return
        self.ev[cam] = dict(id=e["id"], label=C.LBL.get(e["label"], e["label"]), ts=e["start_time"],
                            frames=self._clip(e["id"]))

    @staticmethod
    def _clip(event_id):
        n = int(REPLAY_S * FPS); size = TW * TH * 3
        try:
            c = requests.get(f"{FRIGATE}/api/events/{event_id}/clip.mp4", timeout=60)
            if not c.ok or len(c.content) < 10_000:
                return None
            tmp = os.path.join(C.WORK, f"clip-{event_id}.mp4")   # an mp4 cannot be read from a pipe (moov at the end)
            with open(tmp, "wb") as f:
                f.write(c.content)
            p = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", "2", "-i", tmp, "-an",
                                "-vf", f"setpts=0.5*PTS,fps={FPS},scale={TW}:{TH}:force_original_aspect_ratio=increase,"
                                       f"crop={TW}:{TH}", "-frames:v", str(n), "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                               capture_output=True, timeout=90)
            os.remove(tmp)
            k = len(p.stdout) // size
            return np.frombuffer(p.stdout[:k * size], np.uint8).reshape(k, TH, TW, 3) if k else None
        except Exception as ex:
            C.log(f"parede clip {event_id}: {type(ex).__name__}: {ex}")
            return None


# ------------------------------------------------------------------ main loop
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=0)
    a = ap.parse_args()
    os.makedirs(C.WORK, exist_ok=True)        # clip downloads land here (V1 creates it in its own main)
    enc = C.start_encoder(a.out)
    feeds = [C.Feed(stream, TW, TH) for _, _, stream, _ in CAMS]
    header, replays = Header(), Replays()
    names = [rgba_patch(TW, 40, lambda d, s=site, n=name: _name_pill(d, s, n)) for site, _, _, name in CAMS]
    nosig = _no_signal()
    tags = {}
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    t0, n = time.time(), 0
    try:
        while not stopping.is_set():
            now = time.time()
            if a.seconds and now - t0 > a.seconds:
                break
            frame = np.empty((H, W, 3), np.uint8); frame[:] = BG
            frame[:HB - 10] = header.image()
            ph, tp = phase(now - t0, LIVE_S, REPLAY_S)
            # cycle bar: red = live part, amber = replay part
            y = HB - 8; live_w = int(W * LIVE_S / (LIVE_S + REPLAY_S))
            frame[y:y + 4] = (38, 43, 49)
            if ph == "live":
                frame[y:y + 4, :int(live_w * tp / LIVE_S)] = RED
            else:
                frame[y:y + 4, :live_w] = RED
                frame[y:y + 4, live_w:live_w + int((W - live_w) * tp / REPLAY_S)] = AMBER
            for i, (site, cam, _, _) in enumerate(CAMS):
                r, c = divmod(i, COLS); x0 = G + c * (TW + G); y0 = HB + r * (TH + G)
                ev = replays.ev.get(cam)
                if ev and now - ev["ts"] > EVENT_MAX_AGE:
                    ev = None
                replay = ph == "replay" and ev is not None and ev["frames"] is not None
                if replay:
                    fr_ = ev["frames"]; frame[y0:y0 + TH, x0:x0 + TW] = fr_[min(int(tp * FPS), len(fr_) - 1)]
                elif feeds[i].fresh():
                    frame[y0:y0 + TH, x0:x0 + TW] = feeds[i].frame
                else:
                    frame[y0:y0 + TH, x0:x0 + TW] = nosig
                recent = ev is not None and now - ev["ts"] < RECENT
                if replay or recent:   # amber frame + tag
                    b = 4 if replay else 5
                    frame[y0:y0 + b, x0:x0 + TW] = AMBER; frame[y0 + TH - b:y0 + TH, x0:x0 + TW] = AMBER
                    frame[y0:y0 + TH, x0:x0 + b] = AMBER; frame[y0:y0 + TH, x0 + TW - b:x0 + TW] = AMBER
                    txt = f"{'⟲ ' if replay else ''}{ago(now - ev['ts'], dt.datetime.fromtimestamp(ev['ts'], C.TZ))} · {ev['label']}"
                    key = (i, txt, replay)
                    if key not in tags:
                        if len(tags) > 200:
                            tags.clear()
                        tags[key] = rgba_patch(TW - 20, 34, lambda d, t=txt, rp=replay: _tag(d, t, rp, TW - 20))
                    overlay(frame, x0 + 10, y0 + 10, tags[key])
                overlay(frame, x0, y0 + TH - 46, names[i])
            enc.stdin.write(frame.tobytes())
            n += 1
            delay = t0 + n / FPS - time.time()
            if delay > 0:
                time.sleep(delay)
            elif delay < -2:
                t0 += -delay
    except BrokenPipeError:
        C.log("encoder closed")
    finally:
        for f in feeds:
            f.stop()
        try:
            enc.stdin.close(); enc.wait(5)
        except Exception:
            enc.kill()


def _name_pill(d, site, name):
    tg = d.textlength(site, font=FB15); tl = d.textlength(name, font=FB19)
    d.rounded_rectangle((10, 4, 10 + tg + tl + 50, 36), 8, fill=BG)
    d.text((20, 10), site, fill=AMBER if site == "ARA" else (255, 120, 120), font=FB15)
    d.text((30 + tg, 8), name, fill=FG, font=FB19)


def _tag(d, txt, replay, w):
    tl = d.textlength(txt, font=FB17)
    x = 0 if replay else w - tl - 20       # replay: top left; recent detection while live: top right
    d.rounded_rectangle((x, 0, x + tl + 20, 30), 8, fill=AMBER)
    d.text((x + 10, 5), txt, fill=BG, font=FB17)


def _no_signal():
    im = Image.new("RGB", (TW, TH), BOX)
    ImageDraw.Draw(im).text((TW // 2, TH // 2), "sem sinal", fill=MUTED, font=FB30, anchor="mm")
    return np.asarray(im)


if __name__ == "__main__":
    main()
