import importlib.util
import pathlib
import socket
import subprocess
import types

import pytest

spec = importlib.util.spec_from_file_location("cable_rescue", pathlib.Path(__file__).with_name("cable_rescue.py"))
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)
OWN, MAIN, OTHER = "d8:3a:dd:b3:2a:fd", cr.MAIN_MAC, "fc:40:09:0d:31:70"


@pytest.mark.parametrize("macs, want", [
    (set(), ""), ({OWN}, ""), ({MAIN}, "direct"), ({MAIN.upper(), OWN}, "direct"),
    ({OTHER}, "lan"), ({MAIN, OTHER}, "lan")])
def test_verdict(macs, want):
    assert cr.verdict(macs, OWN) == want


class Wire:
    """Fake packet socket and cable: frames then silence; `gone` unplugs it after n reads."""

    def __init__(self, frames, reads=40):
        self.frames, self.left, self.now = list(frames), reads, 0.0

    def settimeout(self, s):
        pass

    def recvfrom(self, n):
        self.left -= 1
        self.now += 1
        if not self.frames:
            raise socket.timeout
        mac, direction = self.frames.pop(0)
        if mac is None:
            raise socket.timeout
        return b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) + b"\0" * 52, ("eth0", 0x800, direction)

    def carrier(self):
        return self.left > 0


@pytest.fixture
def play(monkeypatch):
    def go(frames, reads=120, answer="ok"):
        w, did = Wire(frames, reads), []

        def sleep(s):
            w.now += s
            w.left -= 1
        monkeypatch.setattr(cr, "carrier", w.carrier)
        monkeypatch.setattr(cr, "own_mac", lambda: OWN)
        monkeypatch.setattr(cr, "time", types.SimpleNamespace(monotonic=lambda: w.now, sleep=sleep))
        monkeypatch.setattr(cr, "share", lambda: did.append("share") or True)
        monkeypatch.setattr(cr, "unshare", lambda: did.append("unshare"))
        monkeypatch.setattr(cr, "peer_ip", lambda: "10.42.77.50")
        monkeypatch.setattr(cr, "repair", lambda ip: did.append("repair") or answer)
        cr.session(w)
        return did
    return go


def test_direct_cable_shares_and_repairs_once(play):
    assert play([(MAIN, 0)] * 3) == ["share", "repair", "unshare"]


def test_normal_network_is_left_alone_even_if_the_main_pi_speaks_first(play):
    assert play([(OTHER, 0)]) == []
    assert play([(MAIN, 0)] * 10 + [(None, 0)] * 20 + [(OTHER, 0)]) == []


def test_silent_cable_does_nothing(play):
    assert play([]) == []


def test_own_frames_do_not_count(play):
    assert play([(OTHER, socket.PACKET_OUTGOING), (MAIN, 0)])[0] == "share"


def test_stops_sharing_when_another_device_appears(play):
    did = play([(MAIN, 0)] + [(None, 0)] * 60 + [(OTHER, 0)], reads=200)
    assert did[0] == "share" and did[-1] == "unshare"


def test_untrusted_key_keeps_sharing_and_retries(play):
    did = play([(MAIN, 0)], reads=300, answer="refused")
    assert did[0] == "share" and did.count("repair") > 1 and did.count("unshare") == 1


def test_repair_reads_the_ssh_answer(monkeypatch):
    monkeypatch.setattr(cr, "payload", lambda: b"")
    for rc, err, want in ((0, b"", "ok"), (255, b"Permission denied (publickey).", "refused"), (1, b"x", "failed")):
        monkeypatch.setattr(cr, "run", lambda *a, **k: subprocess.CompletedProcess(a, rc, b"", err))
        assert cr.repair("10.42.77.50") == want


def test_remote_script_is_valid_shell():
    assert subprocess.run(["sh", "-n", "-c", cr.REMOTE]).returncode == 0


@pytest.fixture
def cmds(monkeypatch):
    out = []

    def run(*c, **k):
        out.append(" ".join(c))
        return subprocess.CompletedProcess(c, 1 if "-D" in c else 0, b"", b"")
    monkeypatch.setattr(cr, "run", run)
    return out


def test_profile_is_deleted_before_the_port_reconnects(cmds):
    cr.unshare()
    assert cmds.index("nmcli connection delete cable-rescue") < cmds.index("nmcli device connect eth0")
    assert not [c for c in cmds if " -I " in c]


def test_sharing_opens_dockers_firewall_for_this_cable_only(cmds):
    assert cr.share()
    opened = [c for c in cmds if " -I DOCKER-USER " in c]
    assert len(opened) == 2 and all("eth0" in c and "10.42.77.0/24" in c for c in opened)
    assert any("connection add save no" in c for c in cmds)
