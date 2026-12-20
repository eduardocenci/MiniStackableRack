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
