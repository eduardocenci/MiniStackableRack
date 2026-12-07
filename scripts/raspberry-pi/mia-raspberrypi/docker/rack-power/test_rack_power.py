#!/usr/bin/env python3
"""Offline tests of rack-power's rule (no UPS, no ssh, no WhatsApp).

    python3 test_rack_power.py
"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nut  # noqa: E402
import rack_power as rp  # noqa: E402


class FakeClock(rp.Clock):
    def __init__(self, t=1_800_000_000.0):
        self.t, self.lock = t, threading.Lock()

    def now(self):
        with self.lock:
            return self.t

    def sleep(self, s):
        with self.lock:
            self.t += max(s, 0.001)

    def set(self, t):
        with self.lock:
            self.t = t


def R(ob=True, charge=100, runtime=1600, load_w=123, lb=False, input_v=None):
    return {"status": "OB DISCHRG" if ob else "OL", "ob": ob, "ol": not ob, "lb": lb, "cal": False,
            "charge": charge, "runtime": runtime, "load_pct": load_w / 6, "load_w": load_w,
            "input_v": (0.0 if ob else 120.0) if input_v is None else input_v, "output_v": 120.0,
            "battery_v": 24.0, "delay_shutdown": 60, "delay_start": 120}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = rp.Config({"MODE": "shadow", "ACTIONS": "dry", "STATE_DIR": self.tmp,
                              "TEST_JID": "test@g.us", "ALERT_JID": "alert@g.us"})
        self.store = rp.Store(os.path.join(self.tmp, "t.db"))
        self.clock = FakeClock()
        self.pr = rp.Prober(self.cfg, self.store, probe=lambda hp: ("open", 1.0))
        self.ex = rp.Executor(self.cfg, self.store, self.clock)
        self.ex.TYPICAL = {k: 0 for k in self.ex.TYPICAL}   # dry workers must not move the shared fake clock
        self.e = rp.Engine(self.cfg, self.store, self.clock, self.ex, self.pr, outbox=None, chart=None)
        self.t0 = self.clock.now()

    def run_to(self, t, reading=None, step=1.0):
        """Step every `step` s from the clock's time to t0+t with `reading` (callable or dict)."""
        while self.clock.now() < self.t0 + t:
            r = reading(self.clock.now() - self.t0) if callable(reading) else (reading or R())
            self.e.step(r, self.clock.now())
            self.join()
            self.clock.set(self.clock.now() + step)

    def join(self):
        for th in list(self.e.workers.values()):
            th.join(5)

    def kinds(self):
        return [m["kind"] for m in self.store.q("SELECT kind FROM outbox ORDER BY id")]

    def actions(self):
        return [e["text"].split(":")[0] for e in self.store.q("SELECT text FROM events WHERE kind='action' ORDER BY id")]


class TestRule(Base):
    def test_blip_is_silent(self):
        self.run_to(8, R())
        self.run_to(30, R(ob=False))
        self.assertEqual(self.kinds(), [])
        self.assertIsNone(self.e.ep)

    def test_short_outage_only_alerts(self):
        self.run_to(50, R())
        self.assertEqual(self.kinds(), ["fall"])
        self.run_to(70, R(ob=False))
        self.assertEqual(self.kinds(), ["fall", "restore_simple"])
        self.assertIsNone(self.e.ep)
        self.assertEqual(self.actions(), [])

    def test_collapsed_percent_in_first_minutes_does_nothing(self):
        # 2026-11-26: 100 → 53 % in 10 s and the LB flag — must not act before 2 min
        # (phase 1 runs on its 1-min timer, but nothing past it)
        self.run_to(119, R(charge=12, runtime=200, lb=True))
        self.assertEqual(self.e.ep["phase"], 1)
        self.assertEqual(self.e.ep["data"]["trigger"]["1"], "1 min na bateria")
        self.assertNotIn("minipc poweroff", self.actions())

    def test_phase1_at_one_minute(self):
        self.run_to(59, R())
        self.assertEqual(self.e.ep["phase"], 0)
        self.run_to(80, R())
        self.assertGreaterEqual(self.e.ep["phase"], 1)
        self.assertEqual(self.e.ep["data"]["trigger"]["1"], "1 min na bateria")
        acts = self.actions()
        self.assertIn("pi monitor-off", acts)
        self.assertIn("nas vm-stop", acts)
        self.assertIn("nas volume", acts)      # NAS_MODE=safemode: no synopoweroff
        self.assertIn("phase1", self.kinds())

    def test_guard_after_holdoff_needs_hold(self):
        # phase 2 normally at 10 min; a low charge held 60 s (after the 2-min hold-off) brings it forward
        low = lambda t: R(charge=30 if t >= 125 else 100)
        self.run_to(170, low)
        self.assertEqual(self.e.ep["phase"], 1)       # 45 s held, needs 60 (phase 1 is the 1-min timer)
        self.run_to(190, low)
        self.assertGreaterEqual(self.e.ep["phase"], 2)
        self.assertIn("bateria 30 %", self.e.ep["data"]["trigger"]["2"])

    def test_phase2_then_3(self):
        self.run_to(700, R())
        self.assertEqual(self.e.ep["phase"], 3)
        self.assertIn("minipc poweroff", self.actions())
        self.assertEqual(self.kinds(), ["fall", "phase1", "phase2"])
        self.assertIn("minipc", self.e.ep["data"]["off"])

    def test_end_drains_without_ups_command(self):
        # 07/12/2026: shutdown.return made the CyberPower restart its output on battery
        rt = lambda t: R(runtime=200 if t >= 900 else 1500)
        self.run_to(960, rt)
        self.assertEqual(self.e.ep["phase"], 4)
        acts = self.actions()
        self.assertNotIn("nut shutdown.return", acts)
        self.assertNotIn("pi poweroff", acts)
        self.assertEqual(self.kinds()[-1], "end")
        self.assertIn("até a bateria acabar", self.store.q("SELECT text FROM outbox WHERE kind='end'")[0]["text"])
        self.assertEqual(self.e.ep["state"], "outage")   # still recording until the Pi dies

    def test_end_action_return_is_v1(self):
        self.cfg.end_action = "return"
        rt = lambda t: R(runtime=200 if t >= 900 else 1500)
        self.run_to(960, rt)
        acts = self.actions()
        self.assertIn("nut shutdown.return", acts)
        self.assertEqual(acts[-1], "pi poweroff")

    def test_early_end_runs_every_phase_in_order(self):
        rt = lambda t: R(runtime=100)
        self.run_to(200, rt)
        self.assertEqual(self.e.ep["phase"], 4)
        acts = self.actions()
        self.assertIn("nas volume", acts)      # NAS_MODE=safemode: no synopoweroff
        self.assertIn("minipc poweroff", acts)
        self.assertEqual(self.kinds()[-1], "end")

    def test_grid_back_wakes_minipc_then_nas(self):
        self.run_to(700, R())                              # phases 1-3 done
        self.pr.state = {n: ("down", 0) for n in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh")}
        self.run_to(712, R(ob=False))
        self.assertEqual(self.e.ep["state"], "return")
        self.assertEqual(self.kinds()[-1], "restore")
        self.run_to(800, R(ob=False))
        self.assertNotIn("wol minipc", self.actions())     # waits 2 min of stable grid
        self.run_to(835, R(ob=False))
        self.assertIn("wol minipc", self.actions())
        self.assertNotIn("wol nas", self.actions())
        for n in ("minipc", "pve", "ha", "docker"):
            self.pr.state[n] = ("open", 0)
        self.run_to(840, R(ob=False))
        self.assertIn("wol nas", self.actions())
        self.pr.state["nas"] = ("open", 0)
        self.run_to(845, R(ob=False))
        self.assertEqual(self.kinds()[-1], "back")
        self.assertIsNone(self.e.ep)

    def test_missing_device_warns_after_15_min(self):
        self.run_to(700, R())
        self.pr.state = {n: ("down", 0) for n in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh")}
        self.run_to(712 + 905, R(ob=False))
        self.assertEqual(self.kinds()[-1], "missing")
        self.assertEqual(self.actions().count("wol minipc"), 2)
        txt = self.store.q("SELECT text FROM outbox WHERE kind='missing'")[0]["text"]
        self.assertIn("Wake-on-LAN minipc: 2×", txt)
        self.assertIn("botão", txt)

    def test_dark_episode_is_resumed_on_boot(self):
        self.run_to(960, lambda t: R(runtime=200 if t >= 900 else 1500))
        last = self.store.last_sample_ts()
        boot = last + 600
        self.clock.set(boot + 40)
        e2 = rp.Engine(self.cfg, self.store, self.clock, self.ex, self.pr, boot_ts=boot)
        self.assertEqual(e2.ep["data"]["dark_to"], boot)
        e2.pr.state = {n: ("open", 0) for n in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh")}
        for _ in range(15):
            e2.step(R(ob=False), self.clock.now())
            self.clock.set(self.clock.now() + 1)
        txt = self.store.q("SELECT text FROM outbox WHERE kind='restore'")[0]["text"]
        self.assertIn("desligado", txt)
        self.assertIn("10 min", txt)

    def test_report_renders(self):
        self.run_to(700, R())
        md = rp.report(self.store, self.cfg, self.e.ep["id"])
        self.assertIn("## Phases", md)
        self.assertIn("1 min na bateria", md)

    def test_recharge_is_tracked_until_full(self):
        low = lambda t: R(charge=40)
        self.run_to(130, low)
        chg = lambda t: dict(R(ob=False, charge=60), status="OL CHRG")
        self.run_to(145, chg)                             # grid back after phase 1 → power-on path
        while self.e.ep:
            self.pr.state = {n: ("open", 0) for n in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh")}
            self.run_to(self.clock.now() - self.t0 + 5, chg)
        eid = self.store.last_episode()["id"]
        self.run_to(self.clock.now() - self.t0 + 300, chg, step=30)
        self.assertNotIn("recharged_ts", self.store.episode(eid)["data"])
        self.run_to(self.clock.now() - self.t0 + 130, R(ob=False, charge=100), step=30)
        ep = self.store.episode(eid)
        self.assertIn("recharged_ts", ep["data"])
        self.assertIn("## Recharge", rp.report(self.store, self.cfg, eid))
        self.assertTrue(self.store.q("SELECT 1 FROM samples WHERE episode_id=? AND ts>?", (eid, ep["end_ts"])))

    def test_recharge_after_empty_battery(self):
        # episode #1 of 07/12/2026 ended at 0 % — must still be tracked (0.0 is falsy)
        self.run_to(130, R(charge=0, runtime=0))
        chg = lambda t: dict(R(ob=False, charge=28), status="OL CHRG")
        while self.e.ep:
            self.pr.state = {n: ("open", 0) for n in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh")}
            self.run_to(self.clock.now() - self.t0 + 5, chg)
        eid = self.store.last_episode()["id"]
        self.assertEqual(self.store.episode(eid)["data"]["min_charge"], 0)
        self.run_to(self.clock.now() - self.t0 + 130, chg, step=30)
        self.assertTrue(self.store.q("SELECT 1 FROM samples WHERE episode_id=? AND ts>?",
                                     (eid, self.store.episode(eid)["end_ts"])))

    def _live_nas(self, volume):
        """ACTIONS=on with ssh stubbed: `volume(n)` answers the n-th `nas volume` call."""
        self.cfg.actions = "on"
        calls = []

        def ssh(eid, target, arg, stdin=None, timeout=60):
            calls.append(f"{target} {arg}")
            if arg == "vm-running":
                return 0, "0"
            if arg == "volume":
                return volume(calls.count("nas volume"))
            return 0, "ok"
        self.ex.ssh = ssh
        return calls

    def test_nas_safemode_is_confirmed_not_powered_off(self):
        calls = self._live_nas(lambda n: (0, "1") if n < 3 else (255, "Permission denied (publickey)"))
        self.run_to(90, R())
        self.assertIn("nas vm-stop", calls)
        self.assertIn("nas volume", calls)
        self.assertNotIn("nas poweroff", calls)
        self.assertEqual(self.e.ep["data"]["notes"]["nas"], "modo seguro")
        txt = self.store.q("SELECT text FROM outbox WHERE kind='phase1'")[0]["text"]
        self.assertIn("NAS em modo seguro", txt)
        self.assertIn("modo seguro", self.store.q("SELECT text FROM outbox WHERE kind='fall'")[0]["text"])

    def _ha(self, ok=True, state="off"):
        calls = []

        def sw(eid, entity, on):
            calls.append(("on" if on else "off", entity))
            self.ex._record(eid, f"ha {'turn_on' if on else 'turn_off'}", entity, self.clock.now(),
                            0 if ok else 1, "")
            return ok
        self.ex.ha_switch = sw
        self.ex.ha_state = lambda entity: state if "switch" in entity else "38.0"
        return calls

    def test_nas_outlet_cut_60s_after_safemode(self):
        self._live_nas(lambda n: (255, "Connection refused"))
        ha = self._ha()
        self.run_to(140, R())                                      # (the worker's wait moves the fake clock)
        self.assertEqual(ha, [("off", "switch.den_power_strip_rack_switch_4")])
        d = self.e.ep["data"]
        self.assertGreaterEqual(d["outlet_off"] - d["off"]["nas"], 60)
        txt = self.store.q("SELECT text FROM outbox WHERE kind='phase1'")[0]["text"]
        self.assertIn("tomada desligada", txt)
        self.assertIn("desligo a tomada", self.store.q("SELECT text FROM outbox WHERE kind='fall'")[0]["text"])

    def test_nas_outlet_not_cut_if_grid_returns_first(self):
        def grid_back_now(n):                                      # the grid returns during the 60-s wait
            self.e.ep["state"] = "return"
            return 255, "Connection refused"
        self._live_nas(grid_back_now)
        ha = self._ha()
        self.run_to(90, R())
        self.assertEqual(ha, [])
        self.assertNotIn("outlet_off", self.e.ep["data"])

    def test_nas_outlet_back_on_before_nas_wol(self):
        self._live_nas(lambda n: (255, "Connection refused"))
        ha = self._ha()
        self.ex.wol = lambda eid, target: ha.append(("wol", target)) or True
        self.run_to(700, R())                                      # cut done, phases 1-3
        self.pr.state = {n: ("down", 0) for n in ("minipc", "pve", "ha", "docker", "nas", "nas_ssh")}
        self.run_to(712, R(ob=False))
        self.run_to(840, R(ob=False))
        self.assertNotIn(("on", "switch.den_power_strip_rack_switch_4"), ha)   # HA not up yet
        for n in ("minipc", "pve", "ha", "docker"):
            self.pr.state[n] = ("open", 0)
        self.run_to(850, R(ob=False))
        self.assertIn(("on", "switch.den_power_strip_rack_switch_4"), ha)
        self.assertNotIn(("wol", "nas"), ha)                       # DSM gets 2 min to boot by itself
        self.run_to(980, R(ob=False))
        self.assertIn(("wol", "nas"), ha)
        self.assertLess(ha.index(("on", "switch.den_power_strip_rack_switch_4")), ha.index(("wol", "nas")))

    def test_nas_outlet_cut_failure_is_reported(self):
        self._live_nas(lambda n: (255, "Connection refused"))
        self._ha(ok=False)
        self.run_to(140, R())
        txt = self.store.q("SELECT text FROM outbox WHERE kind='phase1'")[0]["text"]
        self.assertIn("tomada NÃO desligada", txt)

    def test_nas_falls_back_to_poweroff_if_still_mounted(self):
        calls = self._live_nas(lambda n: (0, "1"))
        self.run_to(90, R())
        self.assertIn("nas poweroff", calls)
        self.assertTrue(self.store.q("SELECT 1 FROM events WHERE kind='fallback'"))

    def test_nas_mode_poweroff_is_v1(self):
        self.cfg.nas_mode = "poweroff"
        calls = self._live_nas(lambda n: (0, "1"))
        self.run_to(90, R())
        self.assertIn("nas poweroff", calls)
        self.assertNotIn("nas volume", calls)

    def test_chart_triggers_follow_config(self):
        tr = rp.chart_triggers(self.cfg)
        self.assertEqual(tr[0][0], 1.0)
        self.assertEqual(tr[0][2], "1 min na bateria")

    def test_log_mode_does_not_queue_for_sending(self):
        self.cfg.mode = "log"
        self.run_to(20, R())
        self.assertEqual(self.store.q("SELECT status FROM outbox")[0]["status"], "logged")


class TestNut(unittest.TestCase):
    def test_parse_and_reading(self):
        v = nut.parse_list(['VAR ups ups.status "OB DISCHRG LB"', 'VAR ups battery.charge "53"',
                            'VAR ups battery.runtime "660"', 'VAR ups ups.load "20"',
                            'VAR ups ups.realpower.nominal "600"', 'VAR ups input.voltage "0.0"',
                            "END LIST VAR ups"], "ups")
        r = nut.reading(v)
        self.assertTrue(r["ob"] and r["lb"])
        self.assertEqual(r["load_w"], 120.0)
        self.assertEqual(r["runtime"], 660.0)

    def test_err(self):
        with self.assertRaises(nut.NutError):
            nut.parse_list(["ERR DATA-STALE"], "ups")


if __name__ == "__main__":
    unittest.main(verbosity=1)
