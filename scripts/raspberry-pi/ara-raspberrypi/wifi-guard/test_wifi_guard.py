import importlib.util
import json
import os
import pathlib
import stat
import types

import pytest

spec = importlib.util.spec_from_file_location("wifi_guard", pathlib.Path(__file__).with_name("wifi_guard.py"))
wg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wg)

S = {"ssid": "Obra_teste", "psk": "example-only-pass"}


class NM:
    """Fake nmcli: profiles = {uuid: (ssid, psk)}; `load` reads the written keyfile."""

    def __init__(self, profiles=None, alive=True):
        self.profiles, self.alive, self.calls = dict(profiles or {}), alive, []

    def __call__(self, *a, timeout=60):
        self.calls.append(a)
        out, rc = "", 0
        if not self.alive:
            rc = 8
        elif "load" in a:
            kv = dict(l.split("=", 1) for l in open(a[-1]).read().splitlines() if "=" in l)
            self.profiles["new"] = (kv["ssid"], kv["psk"])
        elif "UUID,TYPE" in a:
            out = "e1:802-3-ethernet\n" + "".join(f"{u}:802-11-wireless\n" for u in self.profiles)
        elif "-g" in a:
            out = "\n".join(self.profiles[a[-1]]) + "\n"
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(wg, "GOLDEN", str(tmp_path / "g" / "wifi.json"))
    monkeypatch.setattr(wg, "SEED", str(tmp_path / "network-config"))
    monkeypatch.setattr(wg, "NM_DIR", str(tmp_path / "nm"))

    def use(nm, golden=S):
        monkeypatch.setattr(wg, "nmcli", nm)
        if golden is not None:
            wg.write_durable(wg.GOLDEN, golden if isinstance(golden, str) else json.dumps(golden))
        return nm
    return use


def written():
    return os.path.exists(os.path.join(wg.NM_DIR, "wifi-guard.nmconnection"))


def seed():
    pytest.importorskip("yaml")
    with open(wg.SEED, "w") as f:
        f.write('network:\n  wifis:\n    wlan0:\n      access-points:\n'
                f'        "{S["ssid"]}":\n          password: "{S["psk"]}"\n')


def test_present_profile_is_left_alone(box):
    nm = box(NM({"u1": (S["ssid"], S["psk"])}))
    assert wg.main([]) == 0 and not written()
    assert not any("up" in c for c in nm.calls)


def test_missing_profile_is_restored_private_and_silent(box, capsys):
    nm = box(NM())
    assert wg.main([]) == 0
    p = os.path.join(wg.NM_DIR, "wifi-guard.nmconnection")
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert nm.profiles["new"] == (S["ssid"], S["psk"])
    assert S["psk"] not in "".join(capsys.readouterr())


def test_other_network_or_lost_password_counts_as_missing(box):
    box(NM({"u1": ("Outra", "whatever-pass"), "u2": (S["ssid"], "")}))
    assert wg.main([]) == 0 and written()


def test_check_changes_nothing(box):
    box(NM())
    assert wg.main(["--check"]) == 1 and not written()


def test_networkmanager_down_changes_nothing(box):
    box(NM(alive=False))
    assert wg.main([]) == 0 and not written()


@pytest.mark.parametrize("damaged", [None, "", "{", "{}"])
def test_damaged_golden_falls_back_to_seed_and_heals(box, damaged):
    box(NM(), golden=damaged)
    seed()
    assert wg.main([]) == 0 and written()
    assert json.load(open(wg.GOLDEN)) == S


def test_no_source_at_all_fails_loudly(box, capsys):
    box(NM(), golden=None)
    assert wg.main([]) == 1 and not written()
    assert "FAILED" in capsys.readouterr().out


def test_keyfile_escapes():
    k = wg.keyfile({"ssid": "Minha Rede", "psk": "a\\b c12345"})
    assert "ssid=Minha\\sRede\n" in k and "psk=a\\\\b\\sc12345\n" in k


# ── dead link: "connected" while no TCP gets through (20/12 03:14 → 21/12 03:30) ──────────
@pytest.fixture
def link(tmp_path, monkeypatch):
    """Connected wlan0; `answers` = what probe() returns; `bounces` collects reconnects."""
    monkeypatch.setattr(wg, "STATE", str(tmp_path / "run" / "link.json"))
    monkeypatch.setattr(wg, "EVENTS", str(tmp_path / "lib" / "eventos.jsonl"))
    box = types.SimpleNamespace(connected=True, answers={"gw": False, "net": False}, bounces=[])
    monkeypatch.setattr(wg, "wlan_state", lambda: (box.connected, "192.168.1.1", "uuid-1")
                        if box.connected else (False, None, None))
    monkeypatch.setattr(wg, "probe", lambda gw: dict(box.answers))
    monkeypatch.setattr(wg, "bounce", lambda uid: box.bounces.append(uid) or True)
    return box


def events():
    if not os.path.exists(wg.EVENTS):
        return []
    return [json.loads(l)["ev"] for l in open(wg.EVENTS)]


def run(n, t0=0, step=120):
    return [wg.link_guard(False, now=t0 + i * step) for i in range(n)]


def test_healthy_link_does_nothing_and_writes_nothing(link):
    link.answers = {"gw": True, "net": True}
    assert run(5) == [0] * 5 and link.bounces == [] and events() == []


def test_dead_link_bounces_after_three_runs(link):
    assert run(3) == [0, 0, 1]
    assert link.bounces == ["uuid-1"] and events() == ["link_dead", "link_dead", "bounce"]


def test_satellite_down_but_router_answers_is_not_a_dead_link(link):
    link.answers = {"gw": True, "net": False}
    assert run(10) == [0] * 10 and link.bounces == []


def test_backoff_10_20_40_then_hourly(link):
    t, times = 0, []
    while t < 4 * 3600:
        if wg.link_guard(False, now=t):
            times.append(t)
        t += 120
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert gaps[:4] == [600, 1200, 2400, 3600]


def test_recovery_resets_the_backoff_and_is_recorded(link):
    run(3)
    link.answers = {"gw": True, "net": True}
    wg.link_guard(False, now=400)
    assert wg.load_state()["bounces"] == 0 and events()[-1] == "link_ok"
    link.answers = {"gw": False, "net": False}
    assert run(3, t0=1000) == [0, 0, 1]          # fresh episode: no 10-min wait carried over


def test_not_connected_is_left_to_networkmanager(link):
    link.connected = False
    assert run(5) == [0] * 5 and link.bounces == []


def test_check_reports_but_never_bounces(link):
    assert [wg.link_guard(True, now=i) for i in range(5)] == [1] * 5
    assert link.bounces == [] and events() == []


def test_main_runs_the_link_check_when_the_profile_is_present(box, link):
    box(NM({"u1": (S["ssid"], S["psk"])}))
    assert [wg.main([]) for _ in range(3)] == [0, 0, 1] and link.bounces == ["uuid-1"]


def test_refused_counts_as_a_working_path(monkeypatch):
    def refuse(addr, timeout):
        raise ConnectionRefusedError
    monkeypatch.setattr(wg.socket, "create_connection", refuse)
    assert wg.tcp_ok("192.168.1.1", 443)
    monkeypatch.setattr(wg.socket, "create_connection",
                        lambda addr, timeout: (_ for _ in ()).throw(TimeoutError()))
    assert not wg.tcp_ok("192.168.1.1", 53)
