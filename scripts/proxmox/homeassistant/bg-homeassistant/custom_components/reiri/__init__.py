"""Daikin Reiri for Home — local WebSocket control (bg, controller 10.1.3.70)."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import ReiriAuthError, ReiriClient, ReiriError
from .const import DOMAIN, PLATFORMS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = ReiriClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST], entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD],
    )
    try:
        await client.connect()
    except ReiriAuthError as exc:
        raise ConfigEntryAuthFailed(str(exc)) from exc
    except ReiriError as exc:
        await client.stop()
        raise ConfigEntryNotReady(str(exc)) from exc
    client.start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = client
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    client: ReiriClient = hass.data[DOMAIN].pop(entry.entry_id)
    await client.stop()
    return ok
