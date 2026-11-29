"""canteiro-camera-saude.py: the mosaic side of the daily report, on a real sequence.

python -m pytest scripts/raspberry-pi/ara-raspberrypi/canteiro-relay-vigia/test_canteiro_camera_saude.py -q
"""
import datetime
import importlib.util
import os

spec = importlib.util.spec_from_file_location(
    "saude", os.path.join(os.path.dirname(__file__), "canteiro-camera-saude.py"))
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)

DAY = datetime.date(2026, 11, 28)


def ev(hms, kind, lens="fixa", **kw):
    return dict(ts="2026-11-28T%s-0300" % hms, ev=kind, lente=lens, **kw)


def fixa(events):
    return s.day_report(DAY, [], [], events)["mosaico"]


def test_reentry_in_the_same_hole_is_not_a_wait():
    """28/11/2026 11:10: the main of the fixed lens stopped, the substream came after 12.7 s,
    the camera then left the LAN (substream stopped), came back 5 s later - one hole."""
    m = fixa([
        ev("11:10:37", "principal_parou", ultimo="11:10:30", outra_viva=True),
        ev("11:10:45", "sub_entrou", espera_s=12.7),
        ev("11:11:02", "feeder_reiniciado", motivo="30 s sem quadro"),
        ev("11:11:35", "feeder_reiniciado", motivo="30 s sem quadro"),
        ev("11:16:47", "sub_parou", s=363),
        ev("11:16:52", "sub_entrou", espera_s=380.1),
        ev("11:16:56", "principal_voltou", s=384.4),
        ev("11:16:57", "sub_parou", s=5),
    ])
    f = m["lentes"]["fixa"]
    assert f["sub_entrou"] == 1 and f["sub_reentrou"] == 1
    assert f["sub_espera_s_max"] == 12.7 and f["sub_espera_s_mediana"] == 12.7
    assert f["imagem_parada_s"] == 18                 # 12.7 s + the 5 s without the substream
    assert m["feeder_reiniciado"] == {"no_buraco": 2, "fora_de_buraco": 0, "cinza": 0}


def test_hole_without_substream_counts_whole_and_feeder_outside_a_hole_stands_out():
    m = fixa([
        ev("12:17:08", "principal_parou", ultimo="12:17:03", outra_viva=True),
        ev("12:17:10", "principal_voltou", s=6.3),
        ev("12:40:00", "feeder_reiniciado", motivo="30 s sem quadro"),
        ev("12:41:00", "feeder_reiniciado", motivo="cinza 0.97"),
    ])
    f = m["lentes"]["fixa"]
    assert f["sub_entrou"] == 0 and f["sub_espera_s_max"] is None and f["imagem_parada_s"] == 6
    assert m["feeder_reiniciado"] == {"no_buraco": 0, "fora_de_buraco": 1, "cinza": 1}


def test_substream_still_on_screen_when_the_main_stops_again():
    """Main back for under 10 s (the substream stays), then stops again: no new wait."""
    m = fixa([
        ev("09:00:05", "principal_parou", ultimo="09:00:00", outra_viva=True),
        ev("09:00:10", "sub_entrou", espera_s=9.5),
        ev("09:01:00", "principal_voltou", s=60.0),
        ev("09:01:09", "principal_parou", ultimo="09:01:04", outra_viva=True),
        ev("09:02:00", "principal_voltou", s=56.0),
        ev("09:02:10", "sub_saiu", s=120),
    ])
    f = m["lentes"]["fixa"]
    assert f["sub_entrou"] == 1 and f["sub_reentrou"] == 0 and f["imagem_parada_s"] == 10


def test_stall_with_the_substream_still_on_screen_is_covered():
    """28/11/2026 13:34: second stall 15 s after the first ended - the substream never left."""
    o = [dict(ts="2026-11-28T13:33:16-0300", path="canteiro-alt", ev="parou"),
         dict(ts="2026-11-28T13:34:01-0300", path="canteiro-alt", ev="parou")]
    m = [ev("13:33:08", "principal_parou"), ev("13:33:13", "sub_entrou", espera_s=9.7),
         ev("13:33:43", "principal_voltou", s=39.9), ev("13:33:51", "principal_parou"),
         ev("13:35:03", "principal_voltou", s=77.1), ev("13:35:13", "sub_saiu", s=120)]
    assert s.day_report(DAY, o, [], m)["cobertura"]["fixa"] == {"paradas_na_origem": 2, "cobertas_pelo_sub": 2}


def test_a_note_line_without_path_does_not_break_the_report():
    """28/11/2026: a hand-written `nota` line (firmware version) has no `path` key."""
    o = [dict(ts="2026-11-28T15:56:46-0300", ev="nota", texto="firmware"),
         dict(ts="2026-11-28T16:42:27-0300", path="canteiro-alt", ev="parou")]
    assert s.day_report(DAY, o, [], [])["cobertura"]["fixa"]["paradas_na_origem"] == 1
