"""The Reiri interlock thermostat, as pure functions (no I/O, no Home Assistant).

bg runs the AC as a hysteresis thermostat made of four Reiri interlock programs
(app: Configurações → Intertravamento), all on the room temperature ("rt") of one unit:

  cool_on   rt > HIGH  -> {"stat": "on", "mode": "C", "sp": 18}   (18 = full cooling power)
  cool_off  rt < LOW   -> {"stat": "off"}
  heat_on   rt < LOW   -> {"stat": "on", "mode": "H", "sp": 24}   (24 = full heating power)
  heat_off  rt > HIGH  -> {"stat": "off"}

Only one pair is enabled at a time (cool_off and heat_on share a condition). The band
LOW..HIGH (21.0..21.2 on 23/12/2026) is the real comfort setting; the unit setpoint inside
an action is only "how hard", so it is copied from the program, never chosen here.
"""
from __future__ import annotations

import copy

ROLES = ("cool_on", "cool_off", "heat_on", "heat_off")


def _role(prog: dict, point_id: str) -> str | None:
    cond = prog.get("condition") or []
    act = prog.get("action") or []
    if len(cond) != 1 or len(act) != 1:
        return None
    c, (a_pid, a) = cond[0], act[0]
    if c.get("mp") != point_id or a_pid != point_id or c.get("type") != "rt":
        return None
    if not isinstance((c.get("value") or {}).get("fix"), (int, float)):
        return None
    op, stat, mode = c.get("condition"), a.get("stat"), a.get("mode")
    if op == ">" and stat == "on" and mode == "C":
        return "cool_on"
    if op == "<" and stat == "off":
        return "cool_off"
    if op == "<" and stat == "on" and mode == "H":
        return "heat_on"
    if op == ">" and stat == "off":
        return "heat_off"
    return None


def find_roles(programs: dict, point_id: str) -> dict[str, str]:
    """{role: program_id} for the first program matching each role."""
    roles: dict[str, str] = {}
    for prog_id in sorted(programs):
        r = _role(programs[prog_id], point_id)
        if r and r not in roles:
            roles[r] = prog_id
    return roles


def modes(roles: dict) -> list[str]:
    out = []
    if "cool_on" in roles and "cool_off" in roles:
        out.append("cool")
    if "heat_on" in roles and "heat_off" in roles:
        out.append("heat")
    return out


def threshold(programs: dict, prog_id: str) -> float:
    return float(programs[prog_id]["condition"][0]["value"]["fix"])


def band(programs: dict, roles: dict) -> tuple[float | None, float | None]:
    """(LOW, HIGH) of the active pair, else of whichever pair exists."""
    mode = current_mode(programs, roles)
    pairs = [("heat_on", "heat_off")] if mode == "heat" else []
    pairs += [("cool_off", "cool_on"), ("heat_on", "heat_off")]
    for lo, hi in pairs:
        if lo in roles and hi in roles:
            return threshold(programs, roles[lo]), threshold(programs, roles[hi])
    return None, None


def current_mode(programs: dict, roles: dict) -> str:
    def on(r):
        return r in roles and bool(programs[roles[r]].get("exec"))
    if on("cool_on") and on("cool_off"):
        return "cool"
    if on("heat_on") and on("heat_off"):
        return "heat"
    return "off"


def enables_for(mode: str, roles: dict) -> tuple[dict, dict]:
    """(disable first, then enable) so two opposite pairs are never on together."""
    want = {"cool": ("cool_on", "cool_off"), "heat": ("heat_on", "heat_off")}.get(mode, ())
    off = {roles[r]: False for r in ROLES if r in roles and r not in want}
    on = {roles[r]: True for r in want if r in roles}
    return off, on


def with_band(programs: dict, roles: dict, low: float, high: float) -> dict:
    """Copies of the four programs with LOW/HIGH rewritten (for modify_program)."""
    if not low < high:
        raise ValueError(f"low {low} must be below high {high}")
    out = {}
    for role, prog_id in roles.items():
        p = copy.deepcopy(programs[prog_id])
        p["condition"][0]["value"]["fix"] = round(float(high if role in ("cool_on", "heat_off") else low), 1)
        out[prog_id] = p
    return out


def action_now(programs: dict, roles: dict, mode: str, temp: float | None,
               low: float, high: float) -> dict | None:
    """What the enabled pair would do at this room temperature (None inside the band).

    Applied right after a mode or band change, so the unit does not wait for the next
    threshold crossing (it is not known whether the controller re-evaluates on edit)."""
    if temp is None or mode not in ("cool", "heat"):
        return None
    if mode == "cool":
        role = "cool_on" if temp > high else "cool_off" if temp < low else None
    else:
        role = "heat_on" if temp < low else "heat_off" if temp > high else None
    if role is None or role not in roles:
        return None
    return dict(programs[roles[role]]["action"][0][1])


def v1_diffs(programs: dict, roles: dict, v1: dict) -> list[str]:
    """What differs from the frozen v1 configuration (config_v1.json); [] = matches.

    Compared: each role exists, its threshold and its action. Not compared: which pair
    is enabled (that is the mode, which automations are allowed to change) and names."""
    diffs = []
    for role, want in v1["roles"].items():
        pid = roles.get(role)
        if pid is None:
            diffs.append(f"{role}: missing")
            continue
        prog = programs[pid]
        if prog["condition"][0].get("condition") != want["condition"]:
            diffs.append(f"{role}: condition {prog['condition'][0].get('condition')} != {want['condition']}")
        if round(threshold(programs, pid), 1) != round(float(want["threshold"]), 1):
            diffs.append(f"{role}: threshold {threshold(programs, pid)} != {want['threshold']}")
        if prog["action"][0][1] != want["action"]:
            diffs.append(f"{role}: action {prog['action'][0][1]} != {want['action']}")
    return diffs
