import importlib.util
import os
import pathlib
import socket

for name in ["GROUP_JID", "WAHA_KEY"]:   # required at import; nothing is sent here
    os.environ.setdefault(name, "test")

spec = importlib.util.spec_from_file_location(
    "canteiro_watchdog", pathlib.Path(__file__).with_name("canteiro-watchdog.py"))
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)


def test_relay_up_on_either_pi(monkeypatch):
    with socket.create_server(("127.0.0.3", 0)) as standby:
        monkeypatch.setattr(wd, "ARA_PORT", standby.getsockname()[1])
        monkeypatch.setattr(wd, "ARA_HOSTS", ["127.0.0.2", "127.0.0.3"])
        assert wd.relay_up()                      # main down, standby serving
        monkeypatch.setattr(wd, "ARA_HOSTS", ["127.0.0.2"])
        assert not wd.relay_up()
