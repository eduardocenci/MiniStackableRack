"""Offline tests: python3 test_rack_power.py (also run at image build)."""
import unittest
from rack_power import Config, Engine, parse_ups

GRID = {"on_battery": False, "charge": 100.0, "low": False}
BATT = {"on_battery": True, "charge": 90.0, "low": False}


class Fake:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def minipc_off(self):
        self.calls.append("minipc"); return self.ok

    def pi_off(self):
        self.calls.append("pi"); return True

    def wol(self):
        self.calls.append("wol")


class T(unittest.TestCase):
    def setUp(self):
        self.a, self.now = Fake(), 1000.0
        self.e = Engine(Config({}), self.a, boot="b1")

    def run_for(self, s, ups, up=True):
        for _ in range(int(s / 2)):
            self.now += 2
            self.e.step(self.now, ups, up)

    def phase(self):
        return self.e.s["phase"]

    def test_grid_does_nothing(self):
        self.run_for(3600, GRID)
        self.assertEqual((self.a.calls, self.phase()), ([], "idle"))

    def test_minipc_already_down_on_grid_is_left_alone(self):
        self.run_for(3600, GRID, up=False)
        self.assertEqual(self.a.calls, [])

    def test_short_outage(self):
        self.run_for(590, BATT); self.run_for(60, GRID)
        self.assertEqual((self.a.calls, self.phase()), ([], "idle"))

    def test_ten_minutes_then_wake(self):
        self.run_for(606, BATT)
        self.assertEqual(self.a.calls, ["minipc"])
        self.run_for(60, BATT); self.run_for(40, BATT, up=False)
        self.assertEqual(self.phase(), "off")
        self.run_for(1200, BATT, up=False)
        self.assertEqual(self.a.calls, ["minipc"])          # the Pi is never cut in an outage
        self.run_for(100, GRID, up=False)
        self.assertEqual(self.phase(), "off")               # grid not stable yet
        self.run_for(100, GRID, up=False)
        self.assertIn("wol", self.a.calls)
        self.run_for(4, GRID, up=True)
        self.assertEqual(self.phase(), "idle")

    def test_guard_needs_holdoff_and_hold(self):
        low = dict(BATT, charge=20.0)
        self.run_for(110, low); self.assertEqual(self.a.calls, [])
        self.run_for(20, low); self.assertEqual(self.a.calls, ["minipc"])

    def test_guard_glitch_does_not_fire(self):
        self.run_for(200, BATT); self.run_for(30, dict(BATT, low=True)); self.run_for(100, BATT)
        self.assertEqual(self.a.calls, [])

    def test_unknown_ups_never_acts(self):
        self.run_for(3600, None); self.assertEqual(self.a.calls, [])
        self.run_for(10, BATT); self.run_for(3600, None)
        self.assertEqual(self.a.calls, [])                  # lost contact while on battery

    def test_planned(self):
        self.assertTrue(self.e.planned(self.now))
        self.run_for(60, GRID); self.assertEqual(self.a.calls, ["minipc"])
        self.run_for(20, GRID, up=False); self.assertEqual(self.a.calls, ["minipc"])
        self.run_for(20, GRID, up=False); self.assertEqual(self.a.calls, ["minipc", "pi"])
        self.run_for(600, GRID, up=False)                   # still on: must not wake it
        self.assertNotIn("wol", self.a.calls)
        self.assertFalse(self.e.planned(self.now))

    def test_planned_keeps_pi_if_minipc_stays_up(self):
        self.e.planned(self.now); self.run_for(400, GRID)
        self.assertEqual((self.a.calls, self.phase()), (["minipc"], "idle"))

    def test_boot_after_planned(self):
        self.e.planned(self.now); self.run_for(100, GRID, up=False)
        self.a, self.now = Fake(), 5.0
        self.e = Engine(Config({}), self.a, self.e.s, boot="b2")
        self.assertEqual(self.phase(), "returning")
        self.run_for(50, GRID, up=False); self.assertEqual(self.a.calls, [])
        self.run_for(30, GRID, up=False); self.assertEqual(self.a.calls, ["wol"])
        self.run_for(1000, GRID, up=False); self.assertEqual(self.phase(), "idle")

    def test_boot_after_battery_died(self):
        self.run_for(300, BATT)
        self.a, self.now = Fake(), 5.0
        self.e = Engine(Config({}), self.a, self.e.s, boot="b2")
        self.run_for(10, GRID, up=True)
        self.assertEqual((self.a.calls, self.phase()), ([], "idle"))

    def test_service_restart_same_boot_keeps_phase(self):
        self.run_for(660, BATT); self.run_for(40, BATT, up=False)
        e = Engine(Config({}), self.a, self.e.s, boot="b1")
        self.assertEqual(e.s["phase"], "off")

    def test_flapping(self):
        self.run_for(606, BATT); self.run_for(40, BATT, up=False); self.run_for(130, GRID, up=False)
        self.assertEqual(self.phase(), "returning")
        self.run_for(10, BATT, up=False); self.assertEqual(self.phase(), "off")

    def test_parse(self):
        st = {"ts": 100.0, "read_ts": 99.5, "comm_ok": True, "state": "battery",
              "reading": {"battery_pct": 88.0, "flags": {"low_battery": False}}}
        self.assertTrue(parse_ups(st, 15)["on_battery"])
        self.assertIsNone(parse_ups(dict(st, read_ts=10.0), 15))
        self.assertIsNone(parse_ups(dict(st, state="no_comm"), 15))
        self.assertIsNone(parse_ups(dict(st, comm_ok=False), 15))
        self.assertFalse(parse_ups(dict(st, state="returning"), 15)["on_battery"])


if __name__ == "__main__":
    unittest.main()
