"""python -m pytest scripts/raspberry-pi/ara-raspberrypi/canteiro-quadros/ -q"""
import importlib.util
import os
import time

spec = importlib.util.spec_from_file_location(
    "quadros", os.path.join(os.path.dirname(__file__), "canteiro-quadros.py"))
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)


def stream(steps, gaps, running=True):
    st = q.Stream("pt", "rtsp://x/pt")
    st.steps, st.gaps, st.n = list(steps), list(gaps), len(steps) + 1
    st.running = running
    st.last_arrival = time.monotonic()
    return st


def test_jittery_dts_is_not_counted_as_loss():
    # the iM9 stamps 15 fps as 4000/8000 ticks of 1/90000 alternating (0.044/0.089 s)
    steps = [4000 / 90000, 8000 / 90000] * 450
    s = q.summarize(stream(steps, [1 / 15] * 900), time.monotonic(), 60.0)
    assert abs(s["nominal"] - 1 / 15) < 0.002
    assert s["perdidos"] == 0


def test_missing_frames_counted_from_dts_steps():
    steps = [1 / 15] * 100 + [5 / 15] + [1 / 15] * 100   # 4 frames never arrived
    s = q.summarize(stream(steps, [1 / 15] * 201), time.monotonic(), 60.0)
    assert s["perdidos"] == 4


def test_arrival_stutters_bucketed():
    gaps = [1 / 15] * 100 + [0.7, 1.4, 2.6]
    s = q.summarize(stream([1 / 15] * 103, gaps), time.monotonic(), 60.0)
    assert (s["trav_05"], s["trav_1"], s["trav_2"]) == (3, 2, 1)
    assert s["gap_max"] == 2.6


def test_reader_down_counts_as_outage():
    st = stream([], [], running=False)
    st.down_since = time.monotonic() - 30
    s = q.summarize(st, time.monotonic(), 60.0)
    assert 29 <= s["fora_s"] <= 31


def test_presets_cover_the_same_lenses_on_both_hops():
    lab = {h: {x.split("=")[0] for x in p["streams"].split(",")} for h, p in q.PRESETS.items()}
    assert lab["ara"] == lab["bnu"] and len(lab["ara"]) == 8
