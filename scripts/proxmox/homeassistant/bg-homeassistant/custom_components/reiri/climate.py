"""One climate entity per Reiri indoor unit (point type "Ac")."""
from __future__ import annotations

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import ReiriClient
from .const import DOMAIN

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
    async_add_entities(
        ReiriClimate(client, entry, pid)
        for pid, p in client.points.items()
        if p.get("type") == "Ac" and not p.get("no_use")
    )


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
        if (mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(mode)
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None:
            return
        key = self._sp_key() or "csp"
        temp = round(max(self.min_temp, min(self.max_temp, float(temp))) * 2) / 2
        await self._client.operate(self._pid, **{key: temp})
