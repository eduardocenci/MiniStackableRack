"""One climate entity per Reiri indoor unit (point type "Ac")."""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import thermostat as th
from .api import ReiriClient
from .const import DOMAIN

V1 = json.loads((Path(__file__).parent / "config_v1.json").read_text(encoding="utf-8"))

LOCKED = ("Locked by Reiri config v1 (decisão Eduardo 23/12/2026): the band and the 18/24 °C "
          "setpoints change only with his approval, in the Reiri app, then config_v1.json. "
          "Only the mode (off / cool / heat) may be set from Home Assistant.")

# Reiri mode letter <-> HA mode
MODE_TO_HA = {
    "C": HVACMode.COOL,
    "H": HVACMode.HEAT,
    "F": HVACMode.FAN_ONLY,
    "D": HVACMode.DRY,
    "A": HVACMode.HEAT_COOL,
}
HA_TO_MODE = {v: k for k, v in MODE_TO_HA.items()}
# Extra capabilities that live in mode2_cap on some units
MODE2_TO_LETTER = {"RD": "D", "AD": "A"}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    client: ReiriClient = hass.data[DOMAIN][entry.entry_id]
    entities: list[ClimateEntity] = []
    for pid, p in client.points.items():
        if p.get("type") != "Ac" or p.get("no_use"):
            continue
        entities.append(ReiriClimate(client, entry, pid))
        if th.modes(th.find_roles(client.programs, pid)):
            entities.append(ReiriThermostat(client, entry, pid))
    async_add_entities(entities)


class ReiriClimate(ClimateEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, client: ReiriClient, entry: ConfigEntry, pid: str) -> None:
        self._client = client
        self._pid = pid
        p = self._p
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{pid}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.unique_id}_{pid}")},
            name=p.get("name") or pid,
            manufacturer="Daikin",
            model=f"Reiri {client.sys_info.get('model', '')} · {p.get('dev_id', '')}".strip(),
            sw_version=client.sys_info.get("ver"),
        )
        letters = [k for k, ok in (p.get("mode_cap") or {}).items() if ok]
        letters += [MODE2_TO_LETTER[k] for k, ok in (p.get("mode2_cap") or {}).items()
                    if ok and k in MODE2_TO_LETTER]
        self._attr_hvac_modes = [HVACMode.OFF] + [MODE_TO_HA[m] for m in letters if m in MODE_TO_HA]
        feats = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        if p.get("sp_cap"):
            feats |= ClimateEntityFeature.TARGET_TEMPERATURE
        self._attr_supported_features = feats

    @property
    def _p(self) -> dict:
        return self._client.points.get(self._pid, {})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._client.add_listener(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    # --- state ------------------------------------------------------------------
    @property
    def available(self) -> bool:
        return self._client.connected and bool(self._p.get("comm_stat", True))

    @property
    def hvac_mode(self) -> HVACMode:
        p = self._p
        if p.get("stat") != "on":
            return HVACMode.OFF
        return MODE_TO_HA.get(p.get("mode"), HVACMode.AUTO)

    @property
    def hvac_action(self) -> HVACAction | None:
        p = self._p
        if p.get("stat") != "on":
            return HVACAction.OFF
        mode = p.get("actual_mode") or p.get("mode")
        if mode == "F":
            return HVACAction.FAN
        if p.get("defrost") == "on":
            return HVACAction.DEFROSTING
        if p.get("thermo") != "on":
            return HVACAction.IDLE
        return {"C": HVACAction.COOLING, "H": HVACAction.HEATING,
                "D": HVACAction.DRYING}.get(mode, HVACAction.IDLE)

    def _sp_key(self) -> str | None:
        mode = self._p.get("mode")
        if mode == "H":
            return "hsp"
        if mode in ("C", "D", "A"):
            return "csp"
        return None  # fan only: no setpoint

    @property
    def native_current_temperature(self) -> float | None:
        t = self._p.get("temp")
        return t if isinstance(t, (int, float)) else None

    @property
    def native_target_temperature(self) -> float | None:
        key = self._sp_key()
        v = self._p.get(key) if key else None
        return v if isinstance(v, (int, float)) else None

    @property
    def min_temp(self) -> float:
        rng = self._p.get("hsp_range" if self._sp_key() == "hsp" else "csp_range") or [16, 32]
        return float(rng[0])

    @property
    def max_temp(self) -> float:
        rng = self._p.get("hsp_range" if self._sp_key() == "hsp" else "csp_range") or [16, 32]
        return float(rng[1])

    @property
    def extra_state_attributes(self) -> dict:
        p = self._p
        return {
            "reiri_point": self._pid,
            "reiri_mode": p.get("mode"),
            "cool_setpoint": p.get("csp"),
            "heat_setpoint": p.get("hsp"),
            "thermo": p.get("thermo"),
            "filter_sign": p.get("filter"),
            "defrost": p.get("defrost"),
            "remote_onoff_prohibited": p.get("rop_proh"),
            "remote_mode_prohibited": p.get("rmode_proh"),
            "remote_setpoint_prohibited": p.get("rsp_proh"),
        }

    # --- commands ---------------------------------------------------------------
    async def async_turn_on(self) -> None:
        await self._client.operate(self._pid, stat="on")

    async def async_turn_off(self) -> None:
        await self._client.operate(self._pid, stat="off")

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._client.operate(self._pid, stat="off")
            return
        letter = HA_TO_MODE.get(hvac_mode)
        if letter is None:
            raise ValueError(f"unsupported mode {hvac_mode}")
        changes = {"mode": letter}
        if self._p.get("stat") != "on":
            changes["stat"] = "on"
        await self._client.operate(self._pid, **changes)

    async def async_set_temperature(self, **kwargs) -> None:
        # The unit setpoint is part of config v1 (18 = full cooling, 24 = full heating,
        # written by the interlock actions); HA does not change it.
        if kwargs.get(ATTR_TEMPERATURE) is not None:
            raise HomeAssistantError(LOCKED)
        if (mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(mode)


class ReiriThermostat(ClimateEntity):
    """The comfort band kept by the Reiri interlock programs (runs on the controller).

    off / cool / heat enable the matching pair of programs; the target range is LOW..HIGH
    of their room-temperature conditions. See thermostat.py."""

    _attr_has_entity_name = True
    _attr_name = "Termostato"
    _attr_should_poll = False
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.1
    _attr_min_temp = 16.0
    _attr_max_temp = 32.0
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, client: ReiriClient, entry: ConfigEntry, pid: str) -> None:
        self._client = client
        self._pid = pid
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}_{pid}_thermostat"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{entry.unique_id}_{pid}")})
        self._last_mode = "cool"

    @property
    def _roles(self) -> dict:
        return th.find_roles(self._client.programs, self._pid)

    @property
    def _p(self) -> dict:
        return self._client.points.get(self._pid, {})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._client.add_listener(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self._client.connected and bool(th.modes(self._roles))

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return [HVACMode.OFF] + [HVACMode(m) for m in th.modes(self._roles)]

    @property
    def supported_features(self) -> ClimateEntityFeature:
        return (ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
                | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF)

    @property
    def hvac_mode(self) -> HVACMode:
        mode = th.current_mode(self._client.programs, self._roles)
        if mode != "off":
            self._last_mode = mode
        return HVACMode(mode)

    @property
    def hvac_action(self) -> HVACAction | None:
        p = self._p
        if p.get("stat") != "on":
            return HVACAction.OFF if self.hvac_mode == HVACMode.OFF else HVACAction.IDLE
        mode = p.get("actual_mode") or p.get("mode")
        return {"C": HVACAction.COOLING, "H": HVACAction.HEATING,
                "F": HVACAction.FAN}.get(mode, HVACAction.IDLE)

    @property
    def native_current_temperature(self) -> float | None:
        t = self._p.get("temp")
        return t if isinstance(t, (int, float)) else None

    @property
    def native_target_temperature_low(self) -> float | None:
        return th.band(self._client.programs, self._roles)[0]

    @property
    def native_target_temperature_high(self) -> float | None:
        return th.band(self._client.programs, self._roles)[1]

    @property
    def extra_state_attributes(self) -> dict:
        progs, roles = self._client.programs, self._roles
        diffs = th.v1_diffs(progs, roles, V1) if V1.get("point") == self._pid else ["not the v1 unit"]
        return {
            "reiri_point": self._pid,
            "config_v1": not diffs,
            "config_v1_diffs": diffs,
            "interlock_programs": {r: {"id": pid, "name": progs[pid].get("name", "").strip(),
                                       "enabled": bool(progs[pid].get("exec")),
                                       "threshold": th.threshold(progs, pid),
                                       "action": progs[pid]["action"][0][1]}
                                   for r, pid in roles.items()},
        }

    async def _apply_now(self, mode: str) -> None:
        low, high = th.band(self._client.programs, self._roles)
        act = th.action_now(self._client.programs, self._roles, mode,
                            self.native_current_temperature, low, high)
        if act and not all(self._p.get(k) == v for k, v in act.items() if k != "sp"):
            await self._client.operate(self._pid, **act)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        mode = str(hvac_mode)
        if mode != "off" and mode not in th.modes(self._roles):
            raise ValueError(f"unsupported mode {hvac_mode}")
        off, on = th.enables_for(mode, self._roles)
        if off:
            await self._client.enable_programs(off)
        if on:
            await self._client.enable_programs(on)
        if mode == "off":
            if self._p.get("stat") == "on":
                await self._client.operate(self._pid, stat="off")
        else:
            await self._apply_now(mode)

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode(self._last_mode))

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs) -> None:
        # Band frozen as config v1: rewriting thresholds (th.with_band) is kept in the code
        # for a future approved version, but not reachable from a service call.
        if kwargs.get("target_temp_low") is not None or kwargs.get("target_temp_high") is not None:
            if (kwargs.get("target_temp_low"), kwargs.get("target_temp_high")) != (
                    self.native_target_temperature_low, self.native_target_temperature_high):
                raise HomeAssistantError(LOCKED)
        if (mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(mode)
