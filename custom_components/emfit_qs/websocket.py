"""Websocket commands for the bundled card and dashboard strategy."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .card_i18n import card_strings
from .const import (
    DOMAIN,
    WS_CMD_CARD_STRINGS,
    WS_CMD_ENTITIES,
    WS_CMD_HISTORY,
    WS_CMD_REPORT_PERIOD,
    WS_CMD_REPORT_PERIODS,
)
from .report_state import get_report
from .sleep_report import PeriodIndex, ReportValidationError, validate_period_id

_INDEX_KEY = f"{DOMAIN}_period_index"

_REGISTERED_FLAG = f"{DOMAIN}_ws_registered"


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    if hass.data.get(_REGISTERED_FLAG):
        return
    hass.data[_REGISTERED_FLAG] = True
    websocket_api.async_register_command(hass, ws_history)
    websocket_api.async_register_command(hass, ws_entities)
    websocket_api.async_register_command(hass, ws_card_strings)
    websocket_api.async_register_command(hass, ws_report_periods)
    websocket_api.async_register_command(hass, ws_report_period)


def _coordinator(hass: HomeAssistant, connection, msg) -> Any | None:
    """The entry named in msg, else the first loaded one; sends the error itself."""
    coordinators = hass.data.get(DOMAIN, {})
    if not coordinators:
        connection.send_error(msg["id"], "not_found", "No Emfit QS entries loaded")
        return None
    entry_id = msg.get("entry_id")
    if not entry_id:
        return next(iter(coordinators.values()))
    coordinator = coordinators.get(entry_id)
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", f"No Emfit QS entry {entry_id}")
    return coordinator


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CMD_HISTORY,
        vol.Optional("entry_id"): str,
        vol.Optional("since_ms"): int,
        vol.Optional("source", default="auto"): vol.In(["auto", "cloud", "local"]),
        vol.Optional("bed_since_ms"): int,
        vol.Optional("hrv_since_ms"): int,
    }
)
@callback
def ws_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    payload = coordinator.history_payload(
        msg.get("since_ms"),
        msg["source"],
        msg.get("bed_since_ms"),
        msg.get("hrv_since_ms"),
    )
    payload["entryId"] = coordinator.entry.entry_id
    connection.send_result(msg["id"], payload)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CMD_ENTITIES,
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_entities(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """{key: entity_id} for one entry's enabled entities.

    Keys are the entity keys this integration builds unique IDs from
    (unique_id = f"{device_id}_{key}"), so the map holds however the user has
    named or renamed the entities.
    """
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    entry = coordinator.entry
    prefix = f"{coordinator.device_id}_"
    entities: dict[str, str] = {}
    for ent in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if ent.disabled_by is None and ent.unique_id.startswith(prefix):
            entities[ent.unique_id[len(prefix):]] = ent.entity_id
    connection.send_result(
        msg["id"],
        {"entryId": entry.entry_id, "title": entry.title, "entities": entities},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CMD_CARD_STRINGS,
        vol.Required("language"): str,
    }
)
@websocket_api.async_response
async def ws_card_strings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The card's text in the asked language; empty when there is no file for
    it (the card then keeps its built-in English)."""
    strings = await hass.async_add_executor_job(card_strings, msg["language"])
    connection.send_result(msg["id"], {"language": msg["language"], "strings": strings})


def _period_index(hass: HomeAssistant, coordinator: Any) -> PeriodIndex | None:
    """This entry's archive index (built on first use), or None without a
    cloud device."""
    if not getattr(coordinator, "has_cloud", False):
        return None
    cache = hass.data.setdefault(_INDEX_KEY, {})
    key = (coordinator.entry.entry_id, str(coordinator.device_id))
    if key not in cache:
        try:
            cache[key] = PeriodIndex(hass.config.config_dir, coordinator.device_id)
        except ReportValidationError:
            return None
    return cache[key]


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CMD_REPORT_PERIODS,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_report_periods(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Every known sleep period, oldest first: the archived ones, and the ones
    Emfit lists that have not been downloaded ("archived": false)."""
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    index = _period_index(hass, coordinator)
    periods: list[dict[str, Any]] = []
    if index is not None:
        def _load() -> list[dict[str, Any]]:
            index.refresh()
            return index.periods()
        periods = await hass.async_add_executor_job(_load)
    shown = get_report(hass, coordinator.entry.entry_id) or {}
    latest = shown.get("period_id")
    connection.send_result(msg["id"], {
        "entryId": coordinator.entry.entry_id,
        "latestId": None if latest is None else str(latest),
        "isAdmin": bool(connection.user and connection.user.is_admin),
        "periods": periods,
    })


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CMD_REPORT_PERIOD,
        vol.Optional("entry_id"): str,
        vol.Required("period_id"): vol.Any(str, int),
    }
)
@websocket_api.async_response
async def ws_report_period(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One archived period, with the same values, units and rounding the
    report sensors use (sensor.py's table is the single source)."""
    coordinator = _coordinator(hass, connection, msg)
    if coordinator is None:
        return
    index = _period_index(hass, coordinator)
    try:
        period_id = validate_period_id(msg["period_id"])
    except ReportValidationError:
        connection.send_error(msg["id"], "invalid_format", "Unsupported period id")
        return
    summary = None
    if index is not None:
        def _load() -> dict[str, Any] | None:
            index.refresh()
            return index.read(period_id)
        summary = await hass.async_add_executor_job(_load)
    if summary is None:
        connection.send_error(msg["id"], "not_found", "That period is not in the archive")
        return

    from .sensor import _REPORT_METRICS  # (key, name, icon, unit, divisor, decimals)

    scalars = summary.get("scalars") or {}
    values: dict[str, Any] = {}
    units: dict[str, Any] = {}
    for key, _name, _icon, unit, divisor, decimals in _REPORT_METRICS:
        units[key] = unit
        value = scalars.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            values[key] = None
        elif divisor != 1:
            values[key] = round(value / divisor, decimals)
        else:
            values[key] = value
    period = summary.get("period") or {}
    connection.send_result(msg["id"], {
        "entryId": coordinator.entry.entry_id,
        "id": period_id,
        "from": period.get("time_start"),
        "to": period.get("time_end"),
        "fetchedAtUtc": summary.get("fetched_at_utc"),
        "values": values,
        "units": units,
    })
