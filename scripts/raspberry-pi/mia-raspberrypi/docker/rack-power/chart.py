#!/usr/bin/env python3
"""The phase chart of the mia rack on battery → PNG, attached to every WhatsApp
message of rack-power (pedido Eduardo 06/12/2026: "use o gráfico de barras para
mostrar a fase atual; deixe claro quando cada fase é disparada").

One stacked bar per minute on battery (0–15 min, then one per 5 min — the long
Pi-only tail is compressed so the first triggers stay readable):

    rede + 5G + Pi (always on) · monitor · minipc · NAS

- every trigger is a red dashed vertical line with its rule written next to it:
  "GATILHO FASE 1 · 1 min na bateria (ou autonomia < 15 min)" … (rack_power passes
  them from its live thresholds: chart_triggers())
- the phase band on top: the current phase in colour, the others grey;
- AGORA: a vertical line at the current minute; bars before it are what happened
  (devices as they really went off, black tick = UPS load measured), bars after it
  are the plan, faded.

Pillow + DejaVu (Debian python3-pil + fonts-dejavu-core in the image).

    python3 chart.py out.png [minute] [phase]      # preview
"""
import io
import os
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 760
L, R, TOP, BOT = 90, 40, 250, 640          # plot area
SPLIT_MIN, SPLIT_FRAC = 15, 0.62           # 0–15 min get 62 % of the width

BASE_W = 49.0                              # network 38 + 5G 6.5 + Pi 4.5 (measured 2026-12-07)
DEVICES = [  # name, watts, colour — stacking order bottom → top
    ("rede + 5G + Pi", BASE_W, (71, 85, 105)),
    ("monitor do Pi", 17.0, (56, 189, 248)),
    ("minipc (HA, senior)", 12.0, (251, 146, 60)),
    ("NAS", 45.0, (167, 139, 250)),
]
KEY = {"rede + 5G + Pi": "base", "monitor do Pi": "monitor", "minipc (HA, senior)": "minipc", "NAS": "nas"}

# phase → (short label, colour)
PHASES = {
    0: ("FASE 0 · espera", (239, 68, 68)),
    1: ("FASE 1 · NAS + monitor", (234, 179, 8)),
    2: ("FASE 2 · minipc", (249, 115, 22)),
    3: ("FASE 3 · só o Pi", (34, 197, 94)),
    4: ("FASE 4 · fim", (100, 116, 139)),
}

BG, INK, MUTED, GRID, RED = (15, 23, 42), (241, 245, 249), (148, 163, 184), (51, 65, 85), (248, 113, 113)


def _font(size, bold=False):
    names = (["DejaVuSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf"] if bold
             else ["DejaVuSans.ttf", "segoeui.ttf", "arial.ttf"])
    dirs = ["/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts", ""]
    for n in names:
        for d in dirs:
            p = os.path.join(d, n) if d else n
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def default_plan():
    """Planned minutes (on battery) at which each load is gone, strategy v1."""
    return {"monitor": 1.0, "nas": 7.2, "minipc": 11.0, "end": 40.0}   # NAS ~6.2 min after phase 1 (07/12/2026)


def default_triggers():
    return [
        (1.0, "GATILHO FASE 1", "1 min na bateria", "(ou autonomia < 15 min / bateria < 50 %)", 1),
        (10.0, "GATILHO FASE 2", "10 min na bateria", "(ou autonomia < 10 min / bateria < 35 %)", 2),
        (None, "GATILHO FIM", "autonomia < 4 min", "(ou bateria < 15 % / nobreak sinaliza bateria baixa)", 4),
    ]


class Axis:
    def __init__(self, end):
        self.end = max(end + 5, 45)
        self.pw = W - L - R

    def x(self, t):
        t = max(0.0, min(t, self.end))
        if t <= SPLIT_MIN:
            return L + t / SPLIT_MIN * self.pw * SPLIT_FRAC
        return L + self.pw * SPLIT_FRAC + (t - SPLIT_MIN) / (self.end - SPLIT_MIN) * self.pw * (1 - SPLIT_FRAC)

    def slots(self):
        """(t0, t1) of each bar."""
        out = [(m, m + 1) for m in range(SPLIT_MIN)]
        t = SPLIT_MIN
        while t < self.end:
            out.append((t, min(t + 5, self.end)))
            t += 5
        return out


def _y(w, wmax):
    return BOT - w / wmax * (BOT - TOP)


def _fade(c, a=0.32):
    return tuple(int(BG[i] + (c[i] - BG[i]) * a) for i in range(3))


def render(now_min=None, phase=0, plan=None, measured=None, title=None, subtitle=None,
           triggers=None, footer=None, now_label=None):
    """→ PNG bytes.

    now_min   minutes on battery so far (None = plan only, no AGORA line)
    phase     current phase 0–4 (highlighted in the band)
    plan      {"monitor","nas","minipc": minute gone, "end": minute of the end trigger}
              — past values are the real ones, future ones the expectation
    measured  {minute: watts} UPS load read (black ticks)
    """
    plan = {**default_plan(), **(plan or {})}
    triggers = triggers or default_triggers()
    ax = Axis(plan["end"])
    wmax = 140.0
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f_t, f_s, f_m, f_b, f_x = _font(30, True), _font(20), _font(17), _font(17, True), _font(15)

    d.text((L - 50, 22), title or "MIA · nobreak — plano de desligamento (estratégia v1)", font=f_t, fill=INK)
    if subtitle:
        d.text((L - 50, 64), subtitle, font=f_s, fill=MUTED)

    # phase band
    edges = [0.0, 3.0, 10.0, plan["minipc"], plan["end"], ax.end]
    if edges[3] <= edges[2]:
        edges[3] = edges[2] + 1
    band_y0, band_y1 = 104, 136
    for p in range(5):
        x0, x1 = ax.x(edges[p]), ax.x(edges[p + 1])
        lab, col = PHASES[p]
        on = p == phase
        d.rectangle([x0 + 1, band_y0, x1 - 1, band_y1], fill=col if on else _fade(col, 0.22),
                    outline=INK if on else None, width=2 if on else 0)
        txt = lab if d.textlength(lab, font=f_b) < x1 - x0 - 8 else lab.split(" · ")[0].replace("FASE ", "F")
        if d.textlength(txt, font=f_b) < x1 - x0 - 6:
            tw = d.textlength(txt, font=f_b)
            d.text(((x0 + x1 - tw) / 2, band_y0 + 6), txt, font=f_b, fill=BG if on else MUTED)

    # grid + y axis
    for w in range(0, int(wmax) + 1, 20):
        y = _y(w, wmax)
        d.line([L, y, W - R, y], fill=GRID, width=1)
        d.text((L - 12 - d.textlength(f"{w} W", font=f_x), y - 9), f"{w} W", font=f_x, fill=MUTED)

    # bars
    off = {"monitor": plan["monitor"], "nas": plan["nas"], "minipc": plan["minipc"]}
    for t0, t1 in ax.slots():
        mid = (t0 + t1) / 2
        past = now_min is not None and t1 <= now_min + 1e-9
        x0, x1 = ax.x(t0) + 3, ax.x(t1) - 3
        if t0 >= plan["end"]:
            continue
        acc = 0.0
        for name, watts, col in DEVICES:
            k = KEY[name]
            if k != "base" and mid >= off[k]:
                continue
            y0, y1 = _y(acc + watts, wmax), _y(acc, wmax)
            d.rectangle([x0, y0, x1, y1], fill=col if (past or now_min is None) else _fade(col))
            acc += watts
        if measured:
            vals = [measured[k] for k in range(int(t0), int(t1)) if k in measured]
            m = sum(vals) / len(vals) if vals else None
            if m is not None:
                y = _y(m, wmax)
                d.line([x0 - 2, y, x1 + 2, y], fill=INK, width=3)

    # axis break mark + x ticks
    xb = ax.x(SPLIT_MIN)
    for dx in (-5, 3):  # axis break: two slashes on the baseline
        d.line([xb + dx, BOT + 7, xb + dx + 6, BOT - 7], fill=MUTED, width=2)
    for t in list(range(0, SPLIT_MIN + 1, 1)) + list(range(20, int(ax.end) + 1, 5)):
        if t <= SPLIT_MIN and t % 1:
            continue
        x = ax.x(t)
        d.line([x, BOT, x, BOT + 6], fill=MUTED)
        lab = str(t)
        if (t > SPLIT_MIN and t >= 25) or t % 3 == 0 or t == 10:
            d.text((x - d.textlength(lab, font=f_x) / 2, BOT + 10), lab, font=f_x, fill=MUTED)
    d.text((W - R - 230, BOT + 32), "minutos na bateria →", font=f_m, fill=MUTED)

    # triggers
    rows = [146, 146, 146]
    placed = []   # label boxes already drawn: a label that would overlap one goes a row lower
    for i, (t, head, rule, alt, ph) in enumerate(triggers):
        t = plan["end"] if t is None else t
        x = ax.x(t)
        for y in range(int(band_y1), BOT, 12):
            d.line([x, y, x, min(y + 6, BOT)], fill=RED, width=3)
        ty = rows[i]
        lines = [(f"    {head}", f_b, RED), (rule, f_m, INK), (alt, f_x, MUTED)]
        if t is plan["end"] or ph == 4:
            lines[1] = (f"≈ {t:.0f} min · {rule}", f_m, INK)
        wmaxl = max(d.textlength(s, font=f) for s, f, _ in lines)
        tx = x + 8 if x + 8 + wmaxl < W - 10 else x - 8 - wmaxl
        while any(tx < bx1 and tx + wmaxl > bx0 and ty < by1 and ty + 62 > by0 for bx0, by0, bx1, by1 in placed):
            ty += 72
        placed.append((tx - 6, ty - 6, tx + wmaxl + 6, ty + 66))
        pad = 4
        d.rectangle([tx - pad, ty - pad, tx + wmaxl + pad, ty + 62], fill=BG)
        for j, (s, f, c) in enumerate(lines):
            d.text((tx, ty + j * 21), s, font=f, fill=c)
        d.polygon([(tx + 1, ty + 4), (tx + 1, ty + 18), (tx + 14, ty + 11)], fill=RED)  # ▶ (no font needed)

    # AGORA
    if now_min is not None:
        x = ax.x(now_min)
        d.line([x, band_y0 - 8, x, BOT], fill=INK, width=4)
        lab = now_label or f"AGORA · {now_min:.0f} min"
        tw = d.textlength(lab, font=f_b)
        tx = min(max(x - tw / 2, 14), W - tw - 14)
        d.rounded_rectangle([tx - 8, TOP - 34, tx + tw + 8, TOP - 8], radius=6, fill=INK)
        d.text((tx, TOP - 31), lab, font=f_b, fill=BG)

    # legend
    lx, ly = L - 50, H - 52
    for name, watts, col in DEVICES:
        d.rectangle([lx, ly + 3, lx + 18, ly + 21], fill=col)
        s = f"{name} {watts:.0f} W"
        d.text((lx + 26, ly + 1), s, font=f_m, fill=INK)
        lx += 26 + d.textlength(s, font=f_m) + 26
    if measured:
        d.line([lx, ly + 12, lx + 22, ly + 12], fill=INK, width=3)
        d.text((lx + 30, ly + 1), "carga medida no nobreak", font=f_m, fill=INK)
        lx += 30 + d.textlength("carga medida no nobreak", font=f_m) + 20
    if footer:
        d.text((W - R - d.textlength(footer, font=f_x), ly + 3), footer, font=f_x, fill=MUTED)

    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "chart.png"
    now = float(sys.argv[2]) if len(sys.argv) > 2 else None
    ph = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    meas = {m: (123 if m < 3 else 108 if m < 6 else 64) for m in range(int(now or 0))}
    open(out, "wb").write(render(now, ph, measured=meas if now else None,
                                 subtitle=None if now is None else
                                 f"{now:.0f} min na bateria · carga 64 W · bateria 71 % · autonomia estimada 41 min"))
    print(out)
