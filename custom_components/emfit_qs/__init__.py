"""Emfit QS (Cloud) — integration setup."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EmfitCloudClient
from .const import (
    CONF_BUFFER_HOURS,
    CONF_POLL_INTERVAL,
    DEFAULT_BUFFER_HOURS,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
)
from .coordinator import EmfitQsCoordinator
from .websocket import async_register_websocket

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

CONF_DEVICE_ID = "device_id"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = EmfitCloudClient(
        async_get_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    poll = entry.options.get(
        CONF_POLL_INTERVAL, entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)
    )
    buffer_hours = entry.options.get(
        CONF_BUFFER_HOURS, entry.data.get(CONF_BUFFER_HOURS, DEFAULT_BUFFER_HOURS)
    )
    coordinator = EmfitQsCoordinator(
        hass, entry, client, entry.data[CONF_DEVICE_ID], poll, buffer_hours * 3600
    )

    # Register the ws command and the coordinator BEFORE the first refresh:
    # if the cloud hiccups during a restart (observed: transient HTTP 400s),
    # setup retries via ConfigEntryNotReady — meanwhile the card gets an
    # empty-but-valid payload instead of "unknown command". The entry stays
    # registered across retries (each retry overwrites it; unload pops it).
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    async_register_websocket(hass)

    await coordinator.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return ok
