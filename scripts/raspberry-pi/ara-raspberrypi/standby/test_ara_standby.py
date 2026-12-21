import subprocess
import importlib.util
import pathlib
import types

import pytest

spec = importlib.util.spec_from_file_location("ara_standby", pathlib.Path(__file__).with_name("ara_standby.py"))
sb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sb)


def play(s, t, seconds, ok, site=True):
    """Rounds of 30 s; returns ([(when, action)], next t)."""
    acts = []
    for now in range(t, t + seconds, 30):
        a = s.step(now, ok, site)
        if a:
            acts.append((now - t, a))
    return acts, t + seconds


def test_takes_over_after_5_min_and_yields_after_10():
    s = sb.Standby()
    a, t = play(s, 0, 3600, True)
    assert a == []
    a, t = play(s, t, 1800, False)
    assert a == [(300, "start")]
    a, t = play(s, t, 1800, True)
    assert a == [(600, "stop")] and not s.active


def test_short_drops_never_start_it():
    s, t = sb.Standby(), 0
    for _ in range(20):
        a, t = play(s, t, 240, False)
        assert a == []
        _, t = play(s, t, 30, True)


def test_flapping_main_does_not_stop_it_early():
    s = sb.Standby()
    _, t = play(s, 0, 600, False)
    for _ in range(5):
        a, t = play(s, t, 540, True)
        assert a == []
        a, t = play(s, t, 30, False)
        assert a == [] and s.active


def test_never_starts_off_site_and_waits_in_full_on_arrival():
    s = sb.Standby()
    a, t = play(s, 0, 7200, False, site=False)
    assert a == []
    a, _ = play(s, t, 600, False)
    assert a == [(300, "start")]


def test_leaving_the_site_stops_it_at_once():
    s = sb.Standby()
    _, t = play(s, 0, 600, False)
    a, _ = play(s, t, 60, False, site=False)
    assert a == [(0, "stop")]


@pytest.mark.parametrize("open_ports, want", [
    ({("192.168.1.50", 8554), ("192.168.1.50", 5000)}, "lan"),          # Starlink out: LAN still answers
    ({("100.65.218.33", 8554), ("100.65.218.33", 5000)}, "tailnet"),
    ({("192.168.1.50", 5000), ("100.65.218.33", 8554)}, ""),            # relay dead on one path, half on the other
    (set(), ""),
])
def test_main_ok_needs_both_services_on_one_path(monkeypatch, open_ports, want):
    monkeypatch.setattr(sb, "lan_addresses", lambda: ["192.168.1.50"])
    monkeypatch.setattr(sb, "tcp", lambda h, p, timeout=4: (h, p) in open_ports)
    assert sb.main_ok() == want


def test_lan_address_by_mac_ignores_other_networks(monkeypatch):
    def no_mdns(*a):
        raise OSError
    monkeypatch.setattr(sb.socket, "getaddrinfo", no_mdns)
    monkeypatch.setattr(sb, "run", lambda *a, **k: types.SimpleNamespace(stdout=(
        "192.168.1.50 dev wlan0 lladdr 88:A2:9E:3C:7B:9E REACHABLE\n"
        "10.1.1.9 dev eth0 lladdr 88:a2:9e:3c:7b:9d STALE\n192.168.1.7 dev wlan0 FAILED\n")))
    assert sb.lan_addresses() == ["192.168.1.50"]


def test_ups_monitor_only_with_the_cable_and_restart_no(monkeypatch):
    up, upd = [], []
    monkeypatch.setattr(sb, "compose", lambda s, *a: (up.append(s) if a[0] == "up" else None)
                        or types.SimpleNamespace(returncode=0, stdout="cid\n"))
    monkeypatch.setattr(sb, "run", lambda *a, **k: upd.append(a) or types.SimpleNamespace(returncode=0, stdout=""))
    monkeypatch.setattr(sb, "ups_here", lambda: False)
    assert sb.start_all() == [] and "ups-monitor" not in up and up[0] == "canteiro-relay"
    assert ("docker", "update", "--restart=no", "cid") in upd
    up.clear()
    monkeypatch.setattr(sb, "ups_here", lambda: True)
    sb.start_all()
    assert "ups-monitor" in up


def test_heal_updates_netoverview_before_raising_containers(monkeypatch):
    did = []
    monkeypatch.setattr(sb, "run", lambda *c, **k: did.append(c[0]))
    monkeypatch.setattr(sb, "start_all", lambda: did.append("start_all") or ["x"])
    assert sb.heal() == ["x"] and did == ["/usr/local/bin/fleet-image-update", "start_all"]


def test_clock_must_be_synchronized(monkeypatch):
    for out, want in (("yes\n", True), ("no\n", False), ("", False)):
        monkeypatch.setattr(sb, "run", lambda *c, _o=out, **k: subprocess.CompletedProcess(c, 0, _o, ""))
        assert sb.clock_ok() is want
