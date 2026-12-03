"""Manual, response-capable probe for a full Emfit cloud sleep report.

The probe is independent of live sensor updates. It deliberately does not
interpret a response as a finalized night or start a polling schedule.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service

from .api import EmfitApiError, EmfitAuthError
from .const import (
    CONF_REPORT_RETENTION_DAYS,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_REPORT_RETENTION_DAYS,
    DOMAIN,
    MAX_HISTORY_DAYS,
    MAX_REPORT_RETENTION_DAYS,
)
from .history import get_history
from .report_state import publish_report
from .sleep_report import (
    ReportValidationError,
    purge_reports,
    validate_device_id,
    write_report,
)

SERVICE_FETCH_SLEEP_REPORT = "fetch_sleep_report"
SERVICE_IMPORT_HISTORY = "import_sleep_history"
SERVICE_PURGE_REPORTS = "purge_sleep_reports"
_LOCKS_KEY = f"{DOMAIN}_sleep_report_locks"
_SCHEMA = vol.Schema({vol.Optional("config_entry_id"): str})


@callback
def _select_coordinator(hass: HomeAssistant, config_entry_id: str | None) -> Any:
    """Select a configured, loaded entry without guessing between devices."""
    if config_entry_id:
        entry = hass.config_entries.async_get_entry(config_entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError("Select an Emfit QS (Cloud) integration entry.")
    else:
        entries = [
            item for item in hass.config_entries.async_entries(DOMAIN)
            if "device_id" in item.data and "username" in item.data
        ]
        if not entries:
            raise ServiceValidationError(
                "Add an Emfit QS cloud account in Settings > Devices & services first."
            )
        if len(entries) != 1:
            raise ServiceValidationError(
                "More than one Emfit cloud device is configured. "
                "Select the integration using config_entry_id."
            )
        entry = entries[0]
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            "The selected Emfit QS (Cloud) entry has not loaded. "
            "Check its connection in Settings > Devices & services first."
        )
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        raise ServiceValidationError(
            "The Emfit connection is reloading. Try again after it has loaded."
        )
    if coordinator.client is None:
        raise ServiceValidationError(
            "Sleep reports require an Emfit cloud account. "
            "Local push alone does not provide analyzed sleep reports."
        )
    return coordinator


@callback
def async_register_sleep_report_service(hass: HomeAssistant) -> None:
    """Register once at domain setup; keep registration across entry reloads."""
    if hass.services.has_service(DOMAIN, SERVICE_IMPORT_HISTORY):
        return

    async def handle_fetch_sleep_report(call: ServiceCall) -> dict[str, Any] | None:
        coordinator = _select_coordinator(hass, call.data.get("config_entry_id"))
        try:
            device_id = validate_device_id(coordinator.device_id)
        except ReportValidationError as err:
            raise ServiceValidationError(
                "The configured cloud device ID has an unsupported format."
            ) from err

        locks = hass.data.setdefault(_LOCKS_KEY, {})
        lock = locks.setdefault(coordinator.entry.entry_id, asyncio.Lock())
        if lock.locked():
            raise ServiceValidationError(
                "A sleep report fetch is already running for this Emfit device."
            )

        async with lock:
            try:
                payload = await coordinator.client.async_get(
                    f"presence/{device_id}/latest"
                )
            except EmfitAuthError as err:
                raise HomeAssistantError(
                    "Emfit rejected the login. Check the account in the integration settings."
                ) from err
            except EmfitApiError as err:
                status = f" (HTTP {err.status})" if err.status is not None else ""
                raise HomeAssistantError(
                    "Emfit sleep report could not be fetched" + status
                    + ". Check the cloud connection and try again."
                ) from err
            except (aiohttp.ClientError, TimeoutError) as err:
                raise HomeAssistantError(
                    "Emfit sleep report request failed. Check the network and TLS connection."
                ) from err
            except (json.JSONDecodeError, UnicodeError, TypeError, ValueError, AttributeError) as err:
                # The upstream client assumes a JSON object for login. Do not
                # echo a cloud response body, credentials, or token in errors.
                raise HomeAssistantError(
                    "Emfit returned an unexpected response instead of a readable report."
                ) from err

            fetched_at = datetime.now(timezone.utc).isoformat()
            try:
                result = await hass.async_add_executor_job(
                    write_report,
                    hass.config.config_dir,
                    payload,
                    device_id,
                    fetched_at,
                    coordinator.entry.options.get(
                        CONF_REPORT_RETENTION_DAYS, DEFAULT_REPORT_RETENTION_DAYS
                    ),
                )
            except ReportValidationError as err:
                raise HomeAssistantError(str(err)) from err
            except OSError as err:
                raise HomeAssistantError(
                    "The report was fetched but could not be saved to "
                    "emfit_qs_reports. Check free space and write permissions."
                ) from err

            # Only a successfully validated and archived report updates sensors.
            # This also runs for automations that do not request a response.
            publish_report(hass, coordinator.entry.entry_id, result)

        return result if call.return_response else None

    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_FETCH_SLEEP_REPORT,
        handle_fetch_sleep_report,
        schema=_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def handle_import_history(call: ServiceCall) -> None:
        coordinator = _select_coordinator(hass, call.data.get("config_entry_id"))
        job = get_history(hass, coordinator.entry.entry_id)
        if job is None:
            raise ServiceValidationError("The Emfit connection is reloading. Try again shortly.")
        job.async_start(int(call.data.get("days", DEFAULT_HISTORY_DAYS)))

    async_register_admin_service(
        hass, DOMAIN, SERVICE_IMPORT_HISTORY, handle_import_history,
        schema=vol.Schema({
            vol.Optional("config_entry_id"): str,
            vol.Optional("days", default=DEFAULT_HISTORY_DAYS): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=MAX_HISTORY_DAYS)
            ),
        }),
    )

    async def handle_purge(call: ServiceCall) -> dict[str, Any] | None:
        coordinator = _select_coordinator(hass, call.data.get("config_entry_id"))
        try:
            removed = await hass.async_add_executor_job(
                purge_reports, hass.config.config_dir,
                validate_device_id(coordinator.device_id), call.data["older_than_days"],
            )
        except ReportValidationError as err:
            raise ServiceValidationError(str(err)) from err
        except OSError as err:
            raise HomeAssistantError("Could not delete old reports; check permissions.") from err
        result = {"removed_reports": removed}
        return result if call.return_response else None

    async_register_admin_service(
        hass, DOMAIN, SERVICE_PURGE_REPORTS, handle_purge,
        schema=vol.Schema({
            vol.Optional("config_entry_id"): str,
            vol.Required("older_than_days"): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=MAX_REPORT_RETENTION_DAYS)
            ),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )