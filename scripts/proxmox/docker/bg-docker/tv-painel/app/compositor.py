"""tv-painel compositor: one 1920x1080 H.264 stream for the bg living-room TV.

    ┌──────────────── 1280 ────────────────┬──── 612 ────┐
    │ painel.png (redrawn every 60 s)      │ BNU live    │  rotates every 15 s
    │  hall temp + trend, status, % on,    ├─────────────┤
    │  2 h graph, on/off bar w/ durations  │ ARA live    │  rotates every 15 s
    │                                      ├─────────────┤
    │                                      │ Últimos     │  BNU | ARA, 2 each,
    │                                      │ Eventos     │  Frigate preview GIFs
    └──────────────────────────────────────┴─────────────┘

go2rtc starts this ON DEMAND (exec source, see ../go2rtc.yaml) when the TV asks for
`tv_painel`, and stops it (SIGTERM) when nobody watches: no camera traffic and no
encoding while the TV shows something else.

    python compositor.py --out rtsp://127.0.0.1:8554/tv_painel   # go2rtc passes {output}
    python compositor.py --out /tmp/t.mp4 --seconds 20             # local test file
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import threading
import time

import matplotlib
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageSequence

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from logic import ago, rotation  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

TZ = ZoneInfo(os.environ.get("TZ", "America/Sao_Paulo"))

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("WORK_DIR", "/tmp/tv-painel")
FRIGATE_RTSP = os.environ.get("FRIGATE_RTSP", "rtsp://bnu-frigate:8554")
FPS = float(os.environ.get("FPS", "10"))
ROT_S = float(os.environ.get("ROTATE_S", "15"))
BITRATE = os.environ.get("BITRATE", "3M")
# Optional music track (empty = silent video). Any ffmpeg input: an internet-radio URL or a
# local playlist (concat list / file, looped). Since 2026-12-23: Antena 1 Blumenau (FM 88,1),
# set in docker-compose.yml (decisão Eduardo).
AUDIO_URL = os.environ.get("AUDIO_URL", "").strip()
AUDIO_VOLUME = os.environ.get("AUDIO_VOLUME", "1.0").strip() or "1.0"   # gain at the source (0.5 = half)
W, H = 1920, 1080
CX, CW, TH = 1290, 612, 344           # camera column x, width, live tile height
LIVE = [  # (site, [(go2rtc stream on the bnu Frigate, label)], y)
    ("BNU", [("frente_principal", "frente principal"), ("frente_overview", "frente"), ("fundos_overview", "fundos")], 12),
    ("ARA", [("canteiro_fixa_sub", "canteiro 1"), ("canteiro_sub", "canteiro 1 PT"), ("canteiro2_fixa_sub", "canteiro 2")], 368),
]
BY, BH, TB = 724, 344, 44             # Últimos Eventos box
EW, EH = (CW - 3 * 6) // 2, (BH - TB - 3 * 6) // 2
BG = (17, 20, 24); BOX = (27, 31, 37); FG = (232, 234, 237); MUTED = (138, 145, 154)
RED = (229, 72, 77); AMBER = (245, 165, 36); DOT_OFF = (90, 97, 107)
LBL = {"person": "pessoa", "car": "carro", "truck": "caminhão", "motorcycle": "moto", "bicycle": "bicicleta",
       "dog": "cão", "cat": "gato", "bird": "pássaro"}

_FONTS = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
F26 = ImageFont.truetype(os.path.join(_FONTS, "DejaVuSans-Bold.ttf"), 26)
F18 = ImageFont.truetype(os.path.join(_FONTS, "DejaVuSans-Bold.ttf"), 18)
F14 = ImageFont.truetype(os.path.join(_FONTS, "DejaVuSans-Bold.ttf"), 14)
F22 = ImageFont.truetype(os.path.join(_FONTS, "DejaVuSans.ttf"), 22)

_libc = ctypes.CDLL("libc.so.6" if os.path.exists("/lib/libc.so.6") else None, use_errno=True)


def _die_with_parent():
    try:
        _libc.prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG: no orphan ffmpeg if we are killed
    except Exception:
        pass


def spawn(cmd, **kw):
    return subprocess.Popen(cmd, preexec_fn=_die_with_parent, **kw)


def audio_ok(url: str) -> bool:
    """A radio that does not answer must not hold the encoder (go2rtc gives exec 30 s)."""
    if "://" not in url:
        return os.path.exists(url)
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-rw_timeout", "5000000", "-show_entries", "stream=codec_type",
                            "-of", "csv=p=0", url], capture_output=True, text=True, timeout=8)
        return "audio" in r.stdout
    except Exception:
        return False


def log(*a):
    print("compositor:", *a, file=sys.stderr, flush=True)


def fit(im: Image.Image, w: int, h: int) -> Image.Image:
    im = im.convert("RGB"); w0, h0 = im.size
    if w0 / h0 > w / h:
        nw = int(h0 * w / h); im = im.crop(((w0 - nw) // 2, 0, (w0 - nw) // 2 + nw, h0))
    else:
        nh = int(w0 * h / w); im = im.crop((0, (h0 - nh) // 2, w0, (h0 - nh) // 2 + nh))
    return im.resize((w, h), Image.BILINEAR)


def pill(draw, x, y, text, font, dot=None, pad=10):
    tl = draw.textlength(text, font=font)
    hgt = font.size + 14
    x2 = x + pad + (22 if dot else 0) + tl + pad
    draw.rounded_rectangle((x, y, x2, y + hgt), 8, fill=BG)
    tx = x + pad
    if dot:
        r = font.size // 3
        draw.ellipse((tx, y + hgt // 2 - r, tx + 2 * r, y + hgt // 2 + r), fill=dot); tx += 22
    draw.text((tx, y + 6), text, fill=FG, font=font)
    return x2


# ------------------------------------------------------------------ live camera feeds
class Feed:
    """One ffmpeg decoding a Frigate go2rtc stream to CW x TH RGB at FPS; keeps the latest frame."""

    def __init__(self, stream: str, w: int = CW, h: int = TH):
        self.stream, self.frame, self.t, self.w, self.h = stream, None, 0.0, w, h
        self.stop_ev = threading.Event()
        self.proc = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        CW_, TH_ = self.w, self.h
        size = CW_ * TH_ * 3
        while not self.stop_ev.is_set():
            self.proc = spawn(["ffmpeg", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", f"{FRIGATE_RTSP}/{self.stream}",
                               "-an", "-vf", f"fps={FPS},scale={CW_}:{TH_}:force_original_aspect_ratio=increase,crop={CW_}:{TH_}",
                               "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            while not self.stop_ev.is_set():
                buf = self.proc.stdout.read(size)
                if len(buf) < size:
                    break
                self.frame = np.frombuffer(buf, np.uint8).reshape(TH_, CW_, 3); self.t = time.time()
            self.close_proc()
            if not self.stop_ev.is_set():
                log(f"feed {self.stream} ended, retry in 3 s")
                self.stop_ev.wait(3)

    def close_proc(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(2)
            except Exception:
                pass

    def stop(self):
        self.stop_ev.set(); self.close_proc()

    def fresh(self) -> bool:
        return self.frame is not None and time.time() - self.t < 5


class Side:
    """One live tile: rotates through its cameras every ROT_S, pre-starting the next one 3 s early."""

    def __init__(self, site, cams, y, t_start):
        self.site, self.cams, self.y, self.t_start = site, cams, y, t_start
        self.feeds: dict[int, Feed] = {}
        self.labels = {}
        self.nosignal = {}
        for i, (_, name) in enumerate(cams):
            self.labels[i] = self._label(i, name)
            ns = Image.new("RGB", (CW, TH), (30, 34, 40)); d = ImageDraw.Draw(ns)
            d.text((CW // 2, TH // 2 - 30), f"{site} · {name}", fill=MUTED, font=F26, anchor="mm")
            d.text((CW // 2, TH // 2 + 10), "sem sinal", fill=MUTED, font=F22, anchor="mm")
            self.nosignal[i] = np.asarray(ns)

    def _label(self, i, name):
        im = Image.new("RGBA", (CW, 60), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        x2 = pill(d, 10, 6, f"{self.site} · {name}", F26, dot=RED)
        d.rounded_rectangle((x2 - 8, 6, x2 + 66, 6 + 40), 8, fill=BG)
        for j in range(len(self.cams)):
            cx = x2 + 6 + j * 18
            d.ellipse((cx, 21, cx + 10, 31), fill=FG if j == i else DOT_OFF)
        a = np.asarray(im)
        return a[..., :3].astype(np.float32), (a[..., 3:4].astype(np.float32) / 255.0)

    def tick(self, now):
        i, frac = rotation(now - self.t_start, len(self.cams), ROT_S)
        nxt = (i + 1) % len(self.cams)
        want = {i} | ({nxt} if frac * ROT_S > ROT_S - 3 else set())
        for k in want:
            if k not in self.feeds:
                self.feeds[k] = Feed(self.cams[k][0])
        for k in list(self.feeds):
            if k not in want:
                self.feeds.pop(k).stop()
        return i, frac

    def draw(self, canvas, now):
        i, frac = self.tick(now)
        f = self.feeds.get(i)
        tile = f.frame if f and f.fresh() else self.nosignal[i]
        canvas[self.y:self.y + TH, CX:CX + CW] = tile
        rgb, a = self.labels[i]
        y0 = self.y + TH - 60
        region = canvas[y0:y0 + 60, CX:CX + CW].astype(np.float32)
        canvas[y0:y0 + 60, CX:CX + CW] = (rgb * a + region * (1 - a)).astype(np.uint8)
        canvas[self.y + TH - 4:self.y + TH, CX:CX + int(CW * frac)] = RED   # time to next switch

    def stop(self):
        for f in self.feeds.values():
            f.stop()


# ------------------------------------------------------------------ Últimos Eventos
class Events:
    def __init__(self):
        self.path = os.path.join(WORK, "eventos", "eventos.json")
        self.mtime = 0
        self.slots = []     # dict(x, y, frames, durs, ts, start, lbl, txt, pill)

    def reload(self):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return
        if m == self.mtime:
            return
        self.mtime = m
        try:
            feed = json.load(open(self.path))
        except Exception:
            return
        slots = []
        for col, side in enumerate(("bnu", "ara")):
            for row, e in enumerate(feed.get(side, [])[:2]):
                x = CX + 6 + col * (EW + 6); y = BY + TB + 6 + row * (EH + 6)
                frames, durs = [], []
                try:
                    src = Image.open(e["gif"]) if e.get("gif") else None
                    seq = ImageSequence.Iterator(src) if src else []
                    for fr in seq:
                        im = fit(fr, EW, EH); d = ImageDraw.Draw(im)
                        if row == 0:
                            tl = d.textlength(side.upper(), font=F18)
                            d.rounded_rectangle((6, 6, 20 + tl, 34), 6, fill=BG)
                            d.text((13, 9), side.upper(), fill=AMBER, font=F18)
                        frames.append(np.asarray(im)); durs.append(max(60, fr.info.get("duration", 130) or 130))
                except Exception as ex:
                    log(f"evento {e.get('id')}: {ex}")
                if frames:
                    ts = e.get("ts")
                    slots.append(dict(x=x, y=y, frames=frames, durs=durs, ts=ts,
                                      start=dt.datetime.fromtimestamp(ts, TZ) if ts else None,
                                      lbl=LBL.get(e["label"], e["label"]), fixed=f"{e.get('d', '')} {e['t']}".strip(),
                                      txt=None, pill=None))
        self.slots = slots

    @staticmethod
    def _pill(text):
        """RGBA label patch ("há 12 min · carro"), alpha-blended over the GIF frame at draw time."""
        im = Image.new("RGBA", (EW, 30), (0, 0, 0, 0))
        pill(ImageDraw.Draw(im), 0, 2, text, F14, pad=6)
        a = np.asarray(im).astype(np.float32)
        return a[..., :3], a[..., 3:] / 255.0

    def draw(self, canvas, now):
        if self.slots:   # cover the "sem eventos" placeholder of the base
            canvas[BY + TB:BY + BH - 6, CX + 6:CX + CW - 6] = BOX
        for s in self.slots:
            x, y, frames, durs = s["x"], s["y"], s["frames"], s["durs"]
            total = sum(durs)
            ms = (now * 1000) % total
            k = 0
            while ms >= durs[k]:
                ms -= durs[k]; k += 1
            canvas[y:y + EH, x:x + EW] = frames[k]
            # age label, recomputed each frame so "há N min" ticks (pill re-rendered only when the text changes)
            when = ago(now - s["ts"], s["start"]) if s["ts"] else s["fixed"]
            txt = f"{when} · {s['lbl']}"
            if txt != s["txt"]:
                s["txt"], s["pill"] = txt, self._pill(txt)
            rgb, al = s["pill"]
            ly, lx = y + EH - 32, x + 6
            h, w = rgb.shape[0], min(rgb.shape[1], EW - 6)
            reg = canvas[ly:ly + h, lx:lx + w].astype(np.float32)
            canvas[ly:ly + h, lx:lx + w] = (rgb[:, :w] * al[:, :w] + reg * (1 - al[:, :w])).astype(np.uint8)


def static_base(panel_path):
    """Background: painel.png on the left + the empty Últimos Eventos box."""
    im = Image.new("RGB", (W, H), BG)
    try:
        im.paste(Image.open(panel_path).convert("RGB").resize((1280, H)), (0, 0))
    except Exception:
        ImageDraw.Draw(im).text((60, 60), "Ar-condicionado · carregando…", fill=MUTED, font=F26)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((CX, BY, CX + CW, BY + BH), 12, fill=BOX)
    d.ellipse((CX + 14, BY + 15, CX + 28, BY + 29), fill=AMBER)
    d.text((CX + 38, BY + 8), "Últimos Eventos", fill=FG, font=F26)
    d.text((CX + CW // 2, BY + TB + BH // 2 - 30), "sem eventos", fill=MUTED, font=F22, anchor="mm")
    return np.asarray(im).copy()


def start_encoder(out: str):
    """ffmpeg: raw RGB frames on stdin (+ the radio) → H.264 to go2rtc (rtsp://…) or a test .mp4."""
    out_args = (["-f", "rtsp", "-rtsp_transport", "tcp", out] if out.startswith("rtsp")
                else ["-movflags", "+faststart", out])
    audio_in, audio_out = [], ["-an"]
    if AUDIO_URL and not audio_ok(AUDIO_URL):
        log(f"audio source unreachable, starting silent: {AUDIO_URL}")
    elif AUDIO_URL:
        if "://" in AUDIO_URL:   # internet radio: reconnect on drops instead of ending the stream
            src = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_on_network_error", "1",
                   "-reconnect_delay_max", "10"]
        else:                    # local file / playlist: loop forever
            src = ["-stream_loop", "-1"]
        audio_in = [*src, "-thread_queue_size", "1024", "-i", AUDIO_URL]
        audio_out = ["-map", "0:v", "-map", "1:a", "-af", f"volume={AUDIO_VOLUME}", "-c:a", "aac", "-b:a", "128k", "-ac", "2"]
    enc = spawn(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                 "-r", str(FPS), "-i", "-", *audio_in, *audio_out, "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
                 "-g", str(int(FPS * 2)), "-b:v", BITRATE, "-maxrate", BITRATE, "-bufsize", "6M",
                 "-pix_fmt", "yuv420p", *out_args], stdin=subprocess.PIPE)

    return enc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="rtsp://… (go2rtc {output}) or a local .mp4 for tests")
    ap.add_argument("--seconds", type=float, default=0, help="stop after N s (tests)")
    a = ap.parse_args()
    os.makedirs(os.path.join(WORK, "eventos"), exist_ok=True)
    panel_path = os.path.join(WORK, "painel.png")

    children = [spawn([sys.executable, os.path.join(HERE, "painel.py"), "--out", panel_path, "--loop", "60"]),
                spawn([sys.executable, os.path.join(HERE, "eventos.py"), "--dir", os.path.join(WORK, "eventos"), "--loop", "15"])]
    enc = start_encoder(a.out)

    t_start = time.time()
    sides = [Side(site, cams, y, t_start) for site, cams, y in LIVE]
    events = Events()
    stopping = threading.Event()

    def on_term(*_):
        stopping.set()
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    base, base_m, n = static_base(panel_path), -1, 0
    try:
        while not stopping.is_set():
            now = time.time()
            if a.seconds and now - t_start > a.seconds:
                break
            if n % int(FPS) == 0:          # once a second: new panel / new events?
                try:
                    m = os.path.getmtime(panel_path)
                except OSError:
                    m = -1
                if m != base_m:
                    base, base_m = static_base(panel_path), m
                events.reload()
            frame = base.copy()
            events.draw(frame, now)
            for s in sides:
                s.draw(frame, now)
            enc.stdin.write(frame.tobytes())
            n += 1
            delay = t_start + n / FPS - time.time()
            if delay > 0:
                time.sleep(delay)
            elif delay < -2:               # fell behind (slow host): resync instead of bursting
                t_start += -delay
    except BrokenPipeError:
        log("encoder closed")
    finally:
        for s in sides:
            s.stop()
        for c in children:
            c.terminate()
        try:
            enc.stdin.close(); enc.wait(5)
        except Exception:
            enc.kill()


if __name__ == "__main__":
    main()
