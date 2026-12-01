"""Websocket command serving the rolling vitals buffer to the card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, WS_CMD_HISTORY

_REGISTERED_FLAG = f"{DOMAIN}_ws_registered"


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    if hass.data.get(_REGISTERED_FLAG):
        return
    hass.data[_REGISTERED_FLAG] = True
    websocket_api.async_register_command(hass, ws_history)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CMD_HISTORY,
        vol.Optional("entry_id"): str,
        vol.Optional("since_ms"): int,
        vol.Optional("source", default="auto"): vol.In(["auto", "cloud", "local"]),
        vol.Optional("bed_since_ms"): int,
    }
)
@callback
def ws_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coordinators = hass.data.get(DOMAIN, {})
    if not coordinators:
        connection.send_error(msg["id"], "not_found", "No Emfit QS entries loaded")
        return

    entry_id = msg.get("entry_id")
    if entry_id:
        coordinator = coordinators.get(entry_id)
        if coordinator is None:
            connection.send_error(
                msg["id"], "not_found", f"No Emfit QS entry {entry_id}"
            )
            return
    else:
        coordinator = next(iter(coordinators.values()))

    payload = coordinator.history_payload(
        msg.get("since_ms"), msg["source"], msg.get("bed_since_ms")
    )
    payload["entryId"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)
