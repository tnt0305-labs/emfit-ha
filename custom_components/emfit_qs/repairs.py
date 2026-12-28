"""Repair flow: a mat has no push target. Ask before setting one."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import issue_registry as ir

from .config_flow import async_mat_push_url, async_point_mat, webhook_url
from .const import CONF_SERIAL, CONF_TOKEN, CONF_WEBHOOK_ID, DOMAIN


class PushTargetFlow(RepairsFlow):
    """The menu says what would be replaced on the mat. Only its "set_target"
    choice writes anything; "leave" ignores the issue, so we don't ask again."""

    def __init__(self, issue_id: str, data: dict[str, Any]) -> None:
        self._issue_id = issue_id
        self._entry_id = str(data["entry_id"])
        self._host = str(data["host"])
        self._port = int(data["port"])

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return self.async_show_menu(
            step_id="init",
            menu_options=["set_target", "leave"],
            description_placeholders={
                "serial": entry.data.get(CONF_SERIAL, "?") if entry else "?",
                "host": self._host,
            },
        )

    async def async_step_set_target(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """The user chose to set the target (or to try again after an error)."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or CONF_WEBHOOK_ID not in entry.data:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return self.async_abort(reason="not_configured")

        ours = webhook_url(self.hass, entry.data[CONF_WEBHOOK_ID])
        if "<home-assistant-ip>" in ours:
            return self._retry_form("no_internal_url")
        # The notice may be old: look again, and never replace a target that
        # has been set since.
        url = await async_mat_push_url(self.hass, self._host, self._port)
        if url is None:
            return self._retry_form("mat_unreachable")
        if url and url != ours:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
            return self.async_abort(reason="already_set")
        err = await async_point_mat(
            self.hass, self._host, self._port, ours, entry.data.get(CONF_TOKEN)
        )
        if err is not None:
            return self._retry_form(err)
        return self.async_create_entry(data={})

    def _retry_form(self, error: str) -> FlowResult:
        return self.async_show_form(
            step_id="set_target", data_schema=vol.Schema({}), errors={"base": error}
        )

    async def async_step_leave(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        ir.async_ignore_issue(self.hass, DOMAIN, self._issue_id, True)
        return self.async_abort(reason="left_alone")


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    return PushTargetFlow(issue_id, data or {})
