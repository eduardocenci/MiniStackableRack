"""Unit tests for the Reiri interlock thermostat (pure logic, real bg programs as fixture)."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "custom_components" / "reiri"))
import thermostat as th  # noqa: E402

P = "dcpa1:1-00001"


def _prog(name, exec_, op, fix, action):
    return {"name": name, "exec": exec_, "exec_condition": "all", "duration": 0,
            "condition": [{"mp": P, "type": "rt", "condition": op, "value": {"fix": fix}}],
            "action": [[P, action]]}


# as read from the bg controller on 23/12/2026
BG = {
    "intl1": _prog("Ligar Refrigeração ", True, ">", 21.2, {"stat": "on", "sp": 18, "mode": "C"}),
    "intl2": _prog("Desligar Refrigeração ", True, "<", 21.0, {"stat": "off"}),
    "intl3": _prog("Ligar Aquecimento", False, "<", 21.0, {"stat": "on", "sp": 24, "mode": "H"}),
    "intl4": _prog("Desligar Aquecimento ", False, ">", 21.2, {"stat": "off"}),
}


def test_roles_and_mode():
    roles = th.find_roles(BG, P)
    assert roles == {"cool_on": "intl1", "cool_off": "intl2", "heat_on": "intl3", "heat_off": "intl4"}
    assert th.modes(roles) == ["cool", "heat"]
    assert th.current_mode(BG, roles) == "cool"
    assert th.band(BG, roles) == (21.0, 21.2)


def test_other_point_or_shape_is_ignored():
    assert th.find_roles(BG, "dcpa1:1-00002") == {}
    odd = copy.deepcopy(BG)
    odd["intl1"]["condition"].append(odd["intl1"]["condition"][0])
    assert "cool_on" not in th.find_roles(odd, P)


def test_enables_disable_other_pair_first():
    roles = th.find_roles(BG, P)
    assert th.enables_for("heat", roles) == ({"intl1": False, "intl2": False}, {"intl3": True, "intl4": True})
    assert th.enables_for("off", roles) == ({"intl1": False, "intl2": False, "intl3": False, "intl4": False}, {})


def test_with_band_rewrites_all_four_and_keeps_actions():
    roles = th.find_roles(BG, P)
    new = th.with_band(BG, roles, 22.0, 22.5)
    assert {k: v["condition"][0]["value"]["fix"] for k, v in new.items()} == \
        {"intl1": 22.5, "intl2": 22.0, "intl3": 22.0, "intl4": 22.5}
    assert new["intl1"]["action"] == BG["intl1"]["action"]
    assert BG["intl1"]["condition"][0]["value"]["fix"] == 21.2  # input untouched
    try:
        th.with_band(BG, roles, 22.0, 22.0)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_action_now_copies_full_power_setpoint():
    roles = th.find_roles(BG, P)
    assert th.action_now(BG, roles, "cool", 22.7, 21.0, 21.2) == {"stat": "on", "sp": 18, "mode": "C"}
    assert th.action_now(BG, roles, "cool", 20.5, 21.0, 21.2) == {"stat": "off"}
    assert th.action_now(BG, roles, "cool", 21.1, 21.0, 21.2) is None
    assert th.action_now(BG, roles, "heat", 20.5, 21.0, 21.2) == {"stat": "on", "sp": 24, "mode": "H"}
    assert th.action_now(BG, roles, "off", 30, 21.0, 21.2) is None


def test_heat_band_when_heat_active():
    progs = copy.deepcopy(BG)
    for k in progs:
        progs[k]["exec"] = k in ("intl3", "intl4")
    progs["intl3"]["condition"][0]["value"]["fix"] = 19.0
    roles = th.find_roles(progs, P)
    assert th.current_mode(progs, roles) == "heat"
    assert th.band(progs, roles) == (19.0, 21.2)


V1 = __import__("json").loads(
    (Path(__file__).resolve().parent.parent / "custom_components" / "reiri" / "config_v1.json").read_text(encoding="utf-8"))


def test_live_programs_match_v1_file():
    assert th.v1_diffs(BG, th.find_roles(BG, P), V1) == []
    assert (V1["band"]["low"], V1["band"]["high"]) == th.band(BG, th.find_roles(BG, P))


def test_v1_diffs_report_changes_but_not_mode():
    roles = th.find_roles(BG, P)
    heat = copy.deepcopy(BG)
    for k in heat:
        heat[k]["exec"] = not heat[k]["exec"]
    assert th.v1_diffs(heat, roles, V1) == []          # switching mode is allowed
    edited = th.with_band(BG, roles, 21.0, 21.5)
    assert th.v1_diffs({**BG, **edited}, roles, V1) == ["cool_on: threshold 21.5 != 21.2",
                                                       "heat_off: threshold 21.5 != 21.2"]
    sp = copy.deepcopy(BG)
    sp["intl1"]["action"][0][1]["sp"] = 20
    assert th.v1_diffs(sp, roles, V1) == [
        "cool_on: action {'stat': 'on', 'sp': 20, 'mode': 'C'} != {'stat': 'on', 'mode': 'C', 'sp': 18}"]
