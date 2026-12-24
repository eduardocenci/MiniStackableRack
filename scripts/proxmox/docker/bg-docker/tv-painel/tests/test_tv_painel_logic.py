"""Unit tests of tv-painel's pure helpers (app/logic.py, stdlib only)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import logic  # noqa: E402

T = dt.datetime(2026, 12, 23, 20, 0, tzinfo=dt.timezone.utc)


def m(x):
    return T + dt.timedelta(minutes=x)


class Logic(unittest.TestCase):
    def test_fmt_dur(self):
        self.assertEqual(logic.fmt_dur(8), "8m")
        self.assertEqual(logic.fmt_dur(58.4), "58m")
        self.assertEqual(logic.fmt_dur(65), "1h05")
        self.assertEqual(logic.fmt_dur(120), "2h00")

    def test_label_fits(self):
        self.assertFalse(logic.label_fits(30, "4m"))
        self.assertTrue(logic.label_fits(60, "4m"))

    def test_blocks_merge_repeats_and_keep_real_start(self):
        pts = [(m(-30), "cool"), (m(-25), "cool"), (m(10), "off"), (m(20), "off"), (m(30), "cool")]
        b = logic.blocks(pts, m(0), m(40))
        self.assertEqual([x[2] for x in b], ["cool", "off", "cool"])
        self.assertEqual(b[0][0], m(0))        # drawn from the window start
        self.assertEqual(b[0][3], m(-30))      # but its duration counts from the real start
        self.assertEqual(b[-1][1], m(40))      # current block runs to now

    def test_trend(self):
        up = [(m(i), 21.0 + 0.01 * i) for i in range(10)]          # +0.6 °C/h
        flat = [(m(i), 21.2 + (0.05 if i % 2 else 0)) for i in range(10)]
        self.assertEqual(logic.trend_arrow(logic.slope_per_hour(up)), "up")
        self.assertEqual(logic.trend_arrow(logic.slope_per_hour([(t, -v) for t, v in up])), "down")
        self.assertEqual(logic.trend_arrow(logic.slope_per_hour(flat)), "flat")
        self.assertEqual(logic.trend_arrow(logic.slope_per_hour(up[:3])), "")

    def test_rotation(self):
        self.assertEqual(logic.rotation(0, 3, 15), (0, 0.0))
        self.assertEqual(logic.rotation(16, 3, 15)[0], 1)
        self.assertEqual(logic.rotation(46, 3, 15)[0], 0)

    def test_band(self):
        self.assertEqual(logic.band_color_key(21.3, 21.0, 21.2), "above")
        self.assertEqual(logic.band_color_key(20.9, 21.0, 21.2), "below")
        self.assertEqual(logic.band_color_key(21.1, 21.0, 21.2), "in")



class Ago(unittest.TestCase):
    def test_ago(self):
        import datetime as dt
        from logic import ago
        self.assertEqual(ago(20), "agora")
        self.assertEqual(ago(12 * 60 + 5), "há 12 min")
        self.assertEqual(ago(3 * 3600 + 100), "há 3 h")
        self.assertEqual(ago(30 * 3600, dt.datetime(2026, 12, 22, 10, 27)), "22/12")



class Phase(unittest.TestCase):
    def test_cycle(self):
        from logic import phase
        self.assertEqual(phase(0), ("live", 0))
        self.assertEqual(phase(19.5), ("live", 19.5))
        self.assertEqual(phase(21), ("replay", 1))
        self.assertEqual(phase(25), ("live", 0))
        self.assertEqual(phase(49), ("replay", 4))


if __name__ == "__main__":
    unittest.main()
