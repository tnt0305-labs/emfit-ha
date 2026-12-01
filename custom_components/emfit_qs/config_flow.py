"""Config flow: email/password/device id, validated by a real login."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EmfitApiError, EmfitAuthError, EmfitCloudClient
from .const import (
    CONF_BUFFER_HOURS,
    CONF_POLL_INTERVAL,
    DEFAULT_BUFFER_HOURS,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    MAX_BUFFER_HOURS,
    MIN_POLL_INTERVAL,
)

CONF_DEVICE_ID = "device_id"


class EmfitQsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_validate(user_input)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_DEVICE_ID])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Emfit QS {user_input[CONF_DEVICE_ID]}",
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): str,
                    vol.Required(CONF_DEVICE_ID): str,
                    vol.Optional(
                        CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL
                    ): vol.All(int, vol.Range(min=MIN_POLL_INTERVAL, max=600)),
                    vol.Optional(
                        CONF_BUFFER_HOURS, default=DEFAULT_BUFFER_HOURS
                    ): vol.All(int, vol.Range(min=1, max=MAX_BUFFER_HOURS)),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        if user_input is not None:
            merged = {**reauth_entry.data, **user_input}
            errors = await self._async_validate(merged)
            if not errors:
                return self.async_update_reload_and_abort(
                    reauth_entry, data=merged
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def _async_validate(self, data: dict[str, Any]) -> dict[str, str]:
        client = EmfitCloudClient(
            async_get_clientsession(self.hass),
            data[CONF_USERNAME],
            data[CONF_PASSWORD],
        )
        try:
            await client.async_login()
        except EmfitAuthError:
            return {"base": "invalid_auth"}
        except EmfitApiError:
            return {"base": "cannot_connect"}

        if CONF_DEVICE_ID in data:
            try:
                await client.async_get(f"device/status/{data[CONF_DEVICE_ID]}")
            except EmfitApiError:
                return {CONF_DEVICE_ID: "invalid_device"}
        return {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EmfitQsOptionsFlow()


class EmfitQsOptionsFlow(OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current_poll = self.config_entry.options.get(
            CONF_POLL_INTERVAL,
            self.config_entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
        )
        current_buffer = self.config_entry.options.get(
            CONF_BUFFER_HOURS,
            self.config_entry.data.get(CONF_BUFFER_HOURS, DEFAULT_BUFFER_HOURS),
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_POLL_INTERVAL, default=current_poll): vol.All(
                        int, vol.Range(min=MIN_POLL_INTERVAL, max=600)
                    ),
                    vol.Required(CONF_BUFFER_HOURS, default=current_buffer): vol.All(
                        int, vol.Range(min=1, max=MAX_BUFFER_HOURS)
                    ),
                }
            ),
        )
