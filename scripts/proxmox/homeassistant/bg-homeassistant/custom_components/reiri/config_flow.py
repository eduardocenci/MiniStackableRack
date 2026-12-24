from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import ReiriAuthError, ReiriClient, ReiriError
from .const import DOMAIN

SCHEMA = vol.Schema({
    vol.Required(CONF_HOST): str,
    vol.Required(CONF_USERNAME): str,
    vol.Required(CONF_PASSWORD): str,
})


class ReiriConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            client = ReiriClient(
                async_get_clientsession(self.hass), user_input[CONF_HOST],
                user_input[CONF_USERNAME], user_input[CONF_PASSWORD],
            )
            try:
                await client.connect()
            except ReiriAuthError:
                errors["base"] = "invalid_auth"
            except ReiriError:
                errors["base"] = "cannot_connect"
            else:
                mac = client.sys_info.get("macaddr") or user_input[CONF_HOST]
                name = client.sys_info.get("name") or "Reiri"
                await client.stop()
                await self.async_set_unique_id(mac.lower())
                self._abort_if_unique_id_configured(updates={CONF_HOST: user_input[CONF_HOST]})
                return self.async_create_entry(title=f"Reiri {name}", data=user_input)
            finally:
                await client.stop()
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)
