"""Pure helpers of tv-painel (stdlib only, so the CI unit tests need no numpy/PIL)."""
from __future__ import annotations

import datetime as dt

# Hall trend thresholds, °C per hour, over the last TREND_WINDOW_MIN minutes.
TREND_WINDOW_MIN = 10
TREND_FLAT = 0.15


def fmt_dur(minutes: float) -> str:
    """Block label for the on/off bar: 8m, 58m, 1h05."""
    m = int(round(minutes))
    return f"{m}m" if m < 60 else f"{m // 60}h{m % 60:02d}"


def label_fits(width_px: float, label: str) -> bool:
    """A block narrower than its label gets no label (it appears once the block grows)."""
    return width_px >= 24 + 12 * len(label)


def merge_states(points: list[tuple[dt.datetime, str]]) -> list[tuple[dt.datetime, str]]:
    """Collapse repeated rows (HA writes the climate state on every attribute change)
    so each block starts at the real change."""
    out: list[tuple[dt.datetime, str]] = []
    for t, v in sorted(points, key=lambda p: p[0]):
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out


def blocks(points, t0, now):
    """(drawn_start, end, state, real_start) for every block that reaches into [t0, now]."""
    pts = merge_states(points)
    out = []
    for i, (t, s) in enumerate(pts):
        te = pts[i + 1][0] if i + 1 < len(pts) else now
        if te > t0 and t < now:
            out.append((max(t, t0), te, s, t))
    return out


def slope_per_hour(points: list[tuple[dt.datetime, float]]) -> float | None:
    """Least-squares slope in units per hour; None with fewer than 4 points."""
    if len(points) < 4:
        return None
    t0 = points[0][0]
    xs = [(t - t0).total_seconds() / 3600 for t, _ in points]
    ys = [v for _, v in points]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def trend_arrow(slope: float | None) -> str:
    """'up', 'down', 'flat' or '' (no data)."""
    if slope is None:
        return ""
    if slope > TREND_FLAT:
        return "up"
    if slope < -TREND_FLAT:
        return "down"
    return "flat"


def band_color_key(t: float | None, lo: float, hi: float) -> str:
    if t is None:
        return "none"
    if t > hi:
        return "above"
    if t < lo:
        return "below"
    return "in"


def rotation(elapsed_s: float, n: int, period_s: float) -> tuple[int, float]:
    """Which of n cameras shows now, and how far (0..1) into its slot."""
    slot = int(elapsed_s // period_s)
    return slot % n, (elapsed_s % period_s) / period_s


def comma(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def ago(age_s: float, start: "dt.datetime | None" = None) -> str:
    """Event age for the Últimos Eventos labels: 'agora', 'há 12 min', 'há 3 h', then the date 'DD/MM'."""
    m = int(max(0, age_s) // 60)
    if m < 1:
        return "agora"
    if m < 60:
        return f"há {m} min"
    if m < 24 * 60:
        return f"há {m // 60} h"
    return start.strftime("%d/%m") if start is not None else f"há {m // 1440} d"


def phase(elapsed_s: float, live_s: float = 20, replay_s: float = 5) -> tuple[str, float]:
    """V2 camera wall cycle: ('live', t) for live_s seconds, then ('replay', t) for replay_s; t = seconds into it."""
    t = elapsed_s % (live_s + replay_s)
    return ("live", t) if t < live_s else ("replay", t - live_s)
