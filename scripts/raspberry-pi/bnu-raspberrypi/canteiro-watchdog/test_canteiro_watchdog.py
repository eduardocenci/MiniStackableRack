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


def test_relogio_avisa_na_segunda_leitura_ruim_e_na_volta(monkeypatch):
    st = {}
    assert wd.relogio_avisos(st, {"canteiro_fixa": -9.1, "canteiro2_pt": -0.6}) == []
    assert wd.relogio_avisos(st, {"canteiro_fixa": None}) == []             # sem segmento: não conta
    [aviso] = wd.relogio_avisos(st, {"canteiro_fixa": -9.3, "canteiro2_pt": -1.0})
    assert "canteiro_fixa atrasada 9 s" in aviso and "LXC 105" in aviso
    assert wd.relogio_avisos(st, {"canteiro_fixa": -9.2}) == []             # um aviso por episódio
    assert wd.relogio_avisos(st, {"canteiro_fixa": -3.0}) == []             # entre 2 e 4 s: espera
    [volta] = wd.relogio_avisos(st, {"canteiro_fixa": 0.4})
    assert volta.startswith("✅") and "canteiro_fixa" in volta
    assert wd.relogio_avisos(st, {"canteiro_fixa": 6.0}) == []             # novo episódio recomeça
    assert "adiantada" in wd.relogio_avisos(st, {"canteiro_fixa": 6.2})[0]
