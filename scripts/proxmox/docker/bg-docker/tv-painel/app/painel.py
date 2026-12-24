"""Left panel of the TV page (1280x1080 PNG): hall temperature + trend, AC status,
outdoor temperature, % on, the 2 h graph and the on/off bar with durations.

Reads ONLY the bg InfluxDB (bucket `house`, written by bg HA's influxdb integration,
measurement = entity_id): no HA token in this container.

    python painel.py --out /tmp/painel.png            # once
    python painel.py --out /tmp/painel.png --loop 60  # every 60 s (the compositor runs this)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import os
import sys
import time
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mticker  # noqa: E402
import numpy as np  # noqa: E402
import requests  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from logic import (TREND_WINDOW_MIN, band_color_key, blocks, comma, fmt_dur,  # noqa: E402
                   label_fits, slope_per_hour, trend_arrow)

TZ = ZoneInfo(os.environ.get("TZ", "America/Sao_Paulo"))
INFLUX_URL = os.environ.get("INFLUX_URL", "http://host.docker.internal:8086")
INFLUX_ORG = os.environ.get("INFLUX_ORG", "casa-bg")
INFLUX_BUCKET = os.environ.get("INFLUX_BUCKET", "house")
INFLUX_TOKEN = os.environ.get("INFLUX_TOKEN", "")
# Footer: names the radio when the stream carries one, else the page title.
AUDIO_NAME = os.environ.get("AUDIO_NAME", "").strip() if os.environ.get("AUDIO_URL", "").strip() else ""
FOOTER = f"Streaming: {AUDIO_NAME}" if AUDIO_NAME else "Ar-condicionado · Casa BG"
HOURS = 2
# BNU boiler block (top right of the panel, left of the BNU camera): read from the bnu HA REST API
# over the tailnet. No token = the block shows "—".
BOILER_HA_URL = os.environ.get("BOILER_HA_URL", "http://bnu-homeassistant:8123")
BOILER_HA_TOKEN = os.environ.get("BOILER_HA_TOKEN", "")
BOILER_ENTITY = os.environ.get("BOILER_ENTITY", "water_heater.boiler_boiler")
# bg water-mains valve (Aqara Zigbee, bg HA): on = aberto, off = fechado (the bg auto-shutoff
# automation closes it with switch.turn_off). Anything else = "sem sinal".
VALVE_HA_URL = os.environ.get("VALVE_HA_URL", "http://bg-homeassistant:8123")
VALVE_HA_TOKEN = os.environ.get("VALVE_HA_TOKEN", "")
VALVE_ENTITY = os.environ.get("VALVE_ENTITY", "switch.valvula_registro_agua_geral")

AC = "climate.ar_condicionado_1_00"
TH = "climate.ar_condicionado_1_00_termostato"
EXT = "sensor.bg_temperatura_externa"
L1 = "sensor.ar_condicionado_ligado_1h"
L24 = "sensor.ar_condicionado_ligado_24h"
PART = "sensor.ar_condicionado_partidas_24h"

BOXC = "#1b1f25"; RED = "#ff6b5b"; VALVE_RED = "#c42d2d"
BG = "#111418"; FG = "#e8eaed"; MUTED = "#8a919a"; GRID = "#262b31"
BLUE = "#4a9cff"; GREEN = "#1baf7a"; ORANGE = "#ff8a3d"; PURPLE = "#b48cff"
HEAT = "#eb6834"; COOL = "#2a78d6"; OFF = "#3a3f46"
STATE_TXT = {"cool": ("Refrigerando", COOL), "heat": ("Aquecendo", HEAT),
             "fan_only": ("Ventilando", PURPLE), "off": ("Desligado", MUTED)}
MODE_TXT = {"cool": "refrigeração", "heat": "aquecimento", "off": "desligado"}
BAND_COL = {"above": ORANGE, "below": BLUE, "in": GREEN, "none": FG}
ARROW = {"up": ("↑", ORANGE), "down": ("↓", BLUE), "flat": ("→", MUTED), "": ("", MUTED)}


# ------------------------------------------------------------------ InfluxDB
def flux(query: str) -> list[dict]:
    r = requests.post(f"{INFLUX_URL}/api/v2/query", params={"org": INFLUX_ORG},
                      headers={"Authorization": f"Token {INFLUX_TOKEN}",
                               "Content-Type": "application/vnd.flux", "Accept": "application/csv"},
                      data=query, timeout=20)
    r.raise_for_status()
    return [row for row in csv.DictReader(io.StringIO(r.text)) if row.get("_time")]


def _t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(TZ)


def series(meas: str, field: str, start: str) -> list[tuple[dt.datetime, str]]:
    rows = flux(f'from(bucket:"{INFLUX_BUCKET}") |> range(start:{start}) '
                f'|> filter(fn:(r)=> r._measurement=="{meas}" and r._field=="{field}") '
                f'|> keep(columns:["_time","_value"])')
    return [(_t(r["_time"]), r["_value"]) for r in rows]


def last(meas: str, field: str, start: str = "-30d") -> tuple[dt.datetime, str] | None:
    rows = flux(f'from(bucket:"{INFLUX_BUCKET}") |> range(start:{start}) '
                f'|> filter(fn:(r)=> r._measurement=="{meas}" and r._field=="{field}") '
                f'|> last() |> keep(columns:["_time","_value"])')
    return (_t(rows[0]["_time"]), rows[0]["_value"]) if rows else None


def lastf(meas: str, field: str = "value") -> float | None:
    v = last(meas, field)
    try:
        return float(v[1]) if v else None
    except ValueError:
        return None


def collect(now: dt.datetime) -> dict:
    t0 = now - dt.timedelta(hours=HOURS)
    room = [(t, float(v)) for t, v in series(AC, "current_temperature", f"-{HOURS}h")]
    # state blocks: the window plus the last change before it (true length of the first block)
    state = series(AC, "state", f"-{HOURS}h")
    before = flux(f'from(bucket:"{INFLUX_BUCKET}") |> range(start:-30d, stop:-{HOURS}h) '
                  f'|> filter(fn:(r)=> r._measurement=="{AC}" and r._field=="state") '
                  f'|> keep(columns:["_time","_value"])')
    state = [(_t(r["_time"]), r["_value"]) for r in before] + state
    cur_state = last(AC, "state")
    th_state = last(TH, "state")
    return dict(
        t0=t0, now=now, room=room, state=state,
        cur=lastf(AC, "current_temperature"),
        unit_state=cur_state[1] if cur_state else "unknown",
        th_mode=th_state[1] if th_state else "unknown",
        lo=lastf(TH, "target_temp_low") or 21.0,
        hi=lastf(TH, "target_temp_high") or 21.2,
        ext=lastf(EXT), l1=lastf(L1), l24=lastf(L24), part=lastf(PART),
        boiler=boiler(), valve=valve(),
    )


def valve() -> str:
    """'open' | 'closed' | '' (unknown) for the bg water-mains valve."""
    if not VALVE_HA_TOKEN:
        return ""
    try:
        r = requests.get(f"{VALVE_HA_URL}/api/states/{VALVE_ENTITY}", timeout=8,
                         headers={"Authorization": f"Bearer {VALVE_HA_TOKEN}"})
        r.raise_for_status()
        return {"on": "open", "off": "closed"}.get(r.json().get("state"), "")
    except Exception as e:
        print(f"painel: valve: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ""


def boiler() -> dict:
    """{cur, alvo} of the BNU boiler (water_heater current_temperature / temperature); None on failure."""
    if not BOILER_HA_TOKEN:
        return {"cur": None, "alvo": None}
    try:
        r = requests.get(f"{BOILER_HA_URL}/api/states/{BOILER_ENTITY}", timeout=8,
                         headers={"Authorization": f"Bearer {BOILER_HA_TOKEN}"})
        r.raise_for_status()
        a = r.json().get("attributes", {})
        f = lambda v: float(v) if v not in (None, "", "unknown", "unavailable") else None  # noqa: E731
        return {"cur": f(a.get("current_temperature")), "alvo": f(a.get("temperature"))}
    except Exception as e:
        print(f"painel: boiler: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return {"cur": None, "alvo": None}


# ------------------------------------------------------------------ drawing
def pchip(x, y, n=12):
    """Monotone cubic (Fritsch-Carlson): smooth, never overshoots the measured values."""
    if len(x) < 3:
        return x, y
    h = np.diff(x); d = np.diff(y) / h
    m = np.zeros_like(y)
    m[0], m[-1] = d[0], d[-1]
    for k in range(1, len(y) - 1):
        if d[k - 1] * d[k] > 0:
            w1, w2 = 2 * h[k] + h[k - 1], h[k] + 2 * h[k - 1]
            m[k] = (w1 + w2) / (w1 / d[k - 1] + w2 / d[k])
    xs, ys = [], []
    t = np.linspace(0, 1, n, endpoint=False)
    h00, h10, h01, h11 = 2*t**3 - 3*t**2 + 1, t**3 - 2*t**2 + t, -2*t**3 + 3*t**2, t**3 - t**2
    for k in range(len(x) - 1):
        xs.append(x[k] + t * h[k])
        ys.append(h00*y[k] + h10*h[k]*m[k] + h01*y[k+1] + h11*h[k]*m[k+1])
    return np.append(np.concatenate(xs), x[-1]), np.append(np.concatenate(ys), y[-1])


BOX_X0 = 1010   # left edge of the BNU boiler block (panel px); the bg AC header stays left of it


def render(d: dict, out: str, W: int = 1280, H: int = 1080) -> None:
    now, t0 = d["now"], d["t0"]
    lo, hi, cur = d["lo"], d["hi"], d["cur"]
    tcol = BAND_COL[band_color_key(cur, lo, hi)]
    st_txt, st_col = STATE_TXT.get(d["unit_state"], (d["unit_state"], MUTED))
    blks = blocks(d["state"], t0, now)

    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)
    R = fig.canvas.get_renderer()
    X = lambda px: px / W          # noqa: E731
    Y = lambda px: 1 - px / H      # noqa: E731
    right_px = lambda t: t.get_window_extent(R).x1  # noqa: E731
    m, AW = 60, 74

    # --- header: trend arrow · hall temperature · status · stats
    rec = [p for p in d["room"] if p[0] >= now - dt.timedelta(minutes=TREND_WINDOW_MIN)]
    slope = slope_per_hour(rec)
    arrow, acol = ARROW[trend_arrow(slope)]
    fig.text(X(m + AW), Y(50), "Hall", color=MUTED, fontsize=26, va="top")
    fig.text(X(m - 6), Y(112), arrow, color=acol, fontsize=84, fontweight="bold", va="top")
    if slope is not None:
        fig.text(X(m + 2), Y(232), f"{'+' if slope > 0 else ''}{comma(slope)}°/h", color=acol, fontsize=16, va="top")
    fig.text(X(m + AW - 8), Y(88), f"{comma(cur)}°" if cur is not None else "—",
             color=tcol, fontsize=120, fontweight="bold", va="top")
    xr = m + AW + 500
    fig.text(X(xr), Y(50), f"●  {st_txt}", color=st_col, fontsize=26, fontweight="bold", va="top")
    fig.text(X(xr + 4), Y(98), f"termostato: {MODE_TXT.get(d['th_mode'], d['th_mode'])}",
             color=MUTED, fontsize=17, va="top")
    lig_sub = ""
    if d["l24"] is not None and d["part"] is not None:
        lig_sub = f"na última hora\n{d['l24']:.0f} % em 24 h\n{int(d['part'])} partidas em 24 h"
    colw = (BOX_X0 - 30 - xr) / 2
    for i, (lab, val, sub, col) in enumerate([
            ("Lá fora", f"{comma(d['ext'])}°" if d["ext"] is not None else "—", "", PURPLE),
            ("Ligado", f"{d['l1']:.0f} %" if d["l1"] is not None else "—", lig_sub, FG)]):
        x = X(xr + i * colw)
        fig.text(x, Y(145), lab, color=MUTED, fontsize=20, va="top")
        fig.text(x, Y(175), val, color=col, fontsize=38, fontweight="bold", va="top")
        if sub:
            fig.text(x, Y(175 + 38 * 1.6), sub, color=MUTED, fontsize=14, va="top", linespacing=1.4)

    # --- right column of the panel, left of the BNU camera: BNU boiler (top) + bg water valve (below)
    from matplotlib.patches import FancyBboxPatch, Rectangle as Rect
    from matplotlib.lines import Line2D

    def rr(x0, y0, x1, y1, col, r=0.006):
        fig.patches.append(FancyBboxPatch((X(x0), Y(y1)), X(x1) - X(x0), Y(y0) - Y(y1),
                                          boxstyle=f"round,pad=0,rounding_size={r}", transform=fig.transFigure,
                                          facecolor=col, edgecolor="none", zorder=0))

    bx0, bx1 = BOX_X0, W - 2
    cx = (bx0 + bx1) / 2
    # boiler: temperature + alvo only
    rr(bx0, 12, bx1, 176, BOXC, 0.01)
    b = d.get("boiler") or {}
    fig.text(X(bx0 + 18), Y(24), "●", color=RED, fontsize=15, va="top")
    fig.text(X(bx0 + 42), Y(21), "BNU · Boiler", color=FG, fontsize=19, fontweight="bold", va="top")
    fig.text(X(cx), Y(102), f"{comma(b['cur'])}°" if b.get("cur") is not None else "—",
             color=RED if b.get("cur") is not None else MUTED, fontsize=44, fontweight="bold",
             ha="center", va="center")
    if b.get("alvo") is not None:
        fig.text(X(cx), Y(152), f"alvo {comma(b['alvo'])}°", color=MUTED, fontsize=19, ha="center", va="center")
    # valve: dark box when open, red box when closed, grey icon + "sem sinal" when unknown
    vs = d.get("valve", "")
    vy0, vy1 = 188, 356
    rr(bx0, vy0, bx1, vy1, VALVE_RED if vs == "closed" else BOXC, 0.01)
    fig.text(X(cx), Y(vy0 + 12), "Registro de água · BG", color="#ffdcdc" if vs == "closed" else MUTED,
             fontsize=16, ha="center", va="top")
    ic = {"open": GREEN, "closed": "#f5f5f5"}.get(vs, MUTED)
    L, py = 150, vy0 + 86                  # pipe length, pipe centre line
    px0 = cx - L / 2
    rr(px0, py - 11, px0 + L, py + 11, "#962828" if vs == "closed" else "#5a626c", 0.004)
    if vs == "open":                       # water flowing through the pipe
        rr(px0 + 4, py - 7, px0 + L - 4, py + 7, BLUE, 0.003)
        for x_ in (px0 + 18, px0 + L - 32):
            fig.lines.append(Line2D([X(x_), X(x_ + 8), X(x_)], [Y(py - 6), Y(py), Y(py + 6)],
                                    transform=fig.transFigure, color="#e6f0ff", lw=2.5, zorder=3))
    rr(cx - 20, py - 21, cx + 20, py + 21, ic, 0.004)                     # valve body
    fig.patches.append(Rect((X(cx - 3), Y(py - 21)), X(6) - X(0), Y(py - 33) - Y(py - 21),
                            transform=fig.transFigure, facecolor=ic, edgecolor="none", zorder=2))  # stem
    if vs == "closed":                      # handle across the pipe = closed (as on a real ball valve)
        rr(cx - 5, py - 46, cx + 5, py - 30, ic, 0.003)
    else:                                   # handle along the pipe = open
        rr(cx - 38, py - 42, cx + 38, py - 32, ic, 0.003)
    fig.text(X(cx), Y(vy1 - 24), {"open": "Aberto", "closed": "FECHADO"}.get(vs, "sem sinal"),
             color={"open": GREEN, "closed": "#ffffff"}.get(vs, MUTED), fontsize=24, fontweight="bold",
             ha="center", va="center")

    # --- title + legend
    t_ = fig.text(X(m), Y(392), "Últimas 2 horas", color=FG, fontsize=24, fontweight="bold", va="baseline")
    x = right_px(t_) + 40
    for txt, c in [("━ hall", GREEN), (f"▬ faixa {comma(lo)}–{comma(hi)}°", GREEN), ("■ ligado", COOL if d["unit_state"] != "heat" else HEAT)]:
        t_ = fig.text(X(x), Y(392), txt, color=c, fontsize=19, va="baseline")
        x = right_px(t_) + 32

    # --- graph
    left, right = m + 70, W - 40
    ax = fig.add_axes([X(left), Y(880), X(right) - X(left), (880 - 415) / H], facecolor=BG)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(colors=MUTED, labelsize=19, length=0)
    ax.axhspan(lo, hi, color=GREEN, alpha=0.22, lw=0, zorder=1)
    for yv in (lo, hi):
        ax.axhline(yv, color=GREEN, lw=1.2, alpha=0.6, zorder=1)
    for ts, te, s, _ in blks:
        if s in ("cool", "heat", "fan_only"):
            ax.axvspan(ts, te, color=STATE_TXT[s][1], alpha=0.14, lw=0, zorder=0)
    ymin, ymax = lo - 0.2, hi + 0.2
    if d["room"]:
        xs = np.array([mdates.date2num(t) for t, _ in d["room"]]); ys = np.array([v for _, v in d["room"]])
        bins = np.arange(mdates.date2num(t0), mdates.date2num(now) + 1e-9, 2 / 1440)   # 2-min averages
        idx = np.digitize(xs, bins)
        keys = sorted(set(idx))
        bx = np.array([xs[idx == k].mean() for k in keys]); by = np.array([ys[idx == k].mean() for k in keys])
        sx_, sy_ = pchip(bx, by)
        for i in range(len(sx_) - 1):
            mm = (sy_[i] + sy_[i + 1]) / 2
            ax.plot(sx_[i:i + 2], sy_[i:i + 2], color=BAND_COL[band_color_key(mm, lo, hi)], lw=5,
                    solid_capstyle="round", zorder=3)
        ax.plot(bx[-1], by[-1], "o", color=tcol, ms=14, zorder=4)
        ymin, ymax = min(by.min(), lo) - 0.2, max(by.max(), hi) + 0.2
    ax.set_ylim(ymin, ymax)
    ax.set_xlim(t0, now)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: comma(v) + "°"))
    ax.yaxis.set_major_locator(mticker.MultipleLocator(0.2 if ymax - ymin < 1.6 else 0.5))
    ax.grid(axis="y", color=GRID, lw=1); ax.set_axisbelow(True)
    ax.tick_params(axis="x", labelbottom=False)

    # --- on/off bar with durations
    sx = fig.add_axes([X(left), Y(950), X(right) - X(left), 45 / H], facecolor=BG)
    for s in sx.spines.values():
        s.set_visible(False)
    px_per_day = (right - left) / (mdates.date2num(now) - mdates.date2num(t0))
    for ts, te, s, real in blks:
        a, b = mdates.date2num(ts), mdates.date2num(te)
        sx.add_patch(Rectangle((a, 0), b - a, 1, color=OFF if s == "off" else STATE_TXT.get(s, (0, MUTED))[1], lw=0))
        lab = fmt_dur((te - real).total_seconds() / 60)
        if label_fits((b - a) * px_per_day, lab):
            sx.text(a + (b - a) / 2, 0.5, lab, ha="center", va="center", fontsize=18, fontweight="bold",
                    color=FG if s != "off" else "#aab1ba")
    sx.set_xlim(t0, now); sx.set_ylim(0, 1); sx.set_yticks([])
    sx.xaxis.set_major_locator(mdates.MinuteLocator(byminute=[0, 30], tz=TZ))
    sx.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=TZ))
    sx.tick_params(colors=MUTED, labelsize=19, length=0)

    fig.text(X(m), Y(1045), ("♪  " if AUDIO_NAME else "") + FOOTER, color=MUTED, fontsize=17, va="baseline")
    fig.text(X(W - m), Y(1045), f"atualizado {now:%H:%M}", color=MUTED, fontsize=17, ha="right", va="baseline")
    tmp = out + ".tmp.png"
    fig.savefig(tmp, facecolor=BG)
    plt.close(fig)
    os.replace(tmp, out)


def error_card(out: str, msg: str, W: int = 1280, H: int = 1080) -> None:
    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100, facecolor=BG)
    fig.text(0.05, 0.9, "Ar-condicionado · Casa BG", color=MUTED, fontsize=26, va="top")
    fig.text(0.05, 0.75, "Sem dados do InfluxDB", color=ORANGE, fontsize=48, fontweight="bold", va="top")
    fig.text(0.05, 0.62, msg[:120], color=MUTED, fontsize=18, va="top", wrap=True)
    fig.text(0.05, 0.04, f"{dt.datetime.now(TZ):%H:%M}", color=MUTED, fontsize=17)
    tmp = out + ".tmp.png"
    fig.savefig(tmp, facecolor=BG); plt.close(fig); os.replace(tmp, out)


def once(out: str) -> None:
    try:
        render(collect(dt.datetime.now(TZ)), out)
    except Exception as e:  # keep the TV showing something meaningful
        print(f"painel: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        if not os.path.exists(out) or time.time() - os.path.getmtime(out) > 600:
            error_card(out, f"{type(e).__name__}: {e}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/tv-painel/painel.png")
    ap.add_argument("--loop", type=float, default=0, help="seconds between renders (0 = once)")
    a = ap.parse_args()
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    while True:
        t = time.time()
        once(a.out)
        if not a.loop:
            break
        time.sleep(max(1.0, a.loop - (time.time() - t)))


if __name__ == "__main__":
    main()
