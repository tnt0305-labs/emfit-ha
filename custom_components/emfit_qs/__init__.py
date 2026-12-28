"""Emfit QS — integration setup. One entry per mat; it can use the Emfit
cloud, the controller's local push, or both."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import webhook
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .api import EmfitCloudClient
from .const import (
    CONF_AUTO_REPORT,
    CONF_BUFFER_HOURS,
    CONF_HISTORY_DAYS,
    CONF_IMPORT_HISTORY,
    CONF_POLL_INTERVAL,
    CONF_PUSH_SEEN,
    CONF_SERIAL,
    CONF_STALE_S,
    CONF_TOKEN,
    CONF_WEBHOOK_ID,
    DEFAULT_AUTO_REPORT,
    DEFAULT_BUFFER_HOURS,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_STALE_S,
    DOMAIN,
    MIN_POLL_INTERVAL,
    push_target_issue_id,
)
from .auto_report import AutoReportFetcher
from .coordinator import EmfitQsCoordinator
from .history import HISTORY_KEY, EmfitHistoryImport, async_compress_legacy
from .local import EmfitLocalFeed
from .report_state import clear_report
from .services import async_register_sleep_report_service
from .websocket import async_register_websocket

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

CONF_DEVICE_ID = "device_id"

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# The vitals card ships inside the integration (HACS installs only
# custom_components/emfit_qs/), so one install gives both. It is loaded on
# every dashboard as an extra frontend module; no Lovelace resource to add.
# The ?v= query busts browser caches on upgrade. A copy also loaded the old
# way (/local/ resource) is harmless: the card skips its second definition.
CARD_URL = f"/{DOMAIN}/emfit-vitals-card.js"
CARD_PATH = Path(__file__).parent / "frontend" / "emfit-vitals-card.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_PATH), True)]
    )
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
    return True


def _opt(entry: ConfigEntry, key: str, default):
    return entry.options.get(key, entry.data.get(key, default))


def has_cloud(entry: ConfigEntry) -> bool:
    return CONF_USERNAME in entry.data and CONF_DEVICE_ID in entry.data


def has_local(entry: ConfigEntry) -> bool:
    return CONF_WEBHOOK_ID in entry.data and CONF_SERIAL in entry.data


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    buffer_s = _opt(entry, CONF_BUFFER_HOURS, DEFAULT_BUFFER_HOURS) * 3600
    if has_cloud(entry):
        async_register_sleep_report_service(hass)

    client = None
    if has_cloud(entry):
        client = EmfitCloudClient(
            async_get_clientsession(hass),
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
        )
    device_id = entry.data[CONF_DEVICE_ID] if client else entry.data[CONF_SERIAL]
    coordinator = EmfitQsCoordinator(
        hass,
        entry,
        client,
        device_id,
        # Never below the floor agreed with Emfit, even if saved earlier.
        max(int(_opt(entry, CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)), MIN_POLL_INTERVAL),
        buffer_s,
    )

    # Register the ws command and the coordinator BEFORE the first refresh:
    # if the cloud hiccups during a restart (observed: transient HTTP 400s),
    # setup retries via ConfigEntryNotReady — meanwhile the card gets an
    # empty-but-valid payload instead of "unknown command". The entry stays
    # registered across retries (each retry overwrites it; unload pops it).
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    async_register_websocket(hass)

    if has_local(entry):

        @callback
        def on_push() -> None:
            # Readings arrive, so the mat has a push target: nothing to ask.
            ir.async_delete_issue(hass, DOMAIN, push_target_issue_id(entry.entry_id))
            if not entry.data.get(CONF_PUSH_SEEN):
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_PUSH_SEEN: True}
                )

        feed = EmfitLocalFeed(
            hass,
            entry.data[CONF_SERIAL],
            entry.data.get(CONF_TOKEN),
            _opt(entry, CONF_STALE_S, DEFAULT_STALE_S),
            buffer_s,
            coordinator.on_local_update,
            on_push,
        )
        coordinator.attach_local(feed)
        webhook_id = entry.data[CONF_WEBHOOK_ID]
        webhook.async_register(
            hass,
            DOMAIN,
            entry.title,
            webhook_id,
            feed.async_handle_webhook,
            local_only=True,
            allowed_methods=["GET", "POST"],
        )
        entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))
        entry.async_on_unload(feed.async_start())
    else:
        # Local push was turned off: stop asking about its target.
        ir.async_delete_issue(hass, DOMAIN, push_target_issue_id(entry.entry_id))

    if client:
        if coordinator.has_local:
            # With a local feed, a cloud outage at startup must not hold the
            # whole entry back: refresh, and let the poll retry on its own.
            await coordinator.async_refresh()
        else:
            await coordinator.async_config_entry_first_refresh()

    if client:
        history = EmfitHistoryImport(hass, entry, coordinator)
        await history.async_load()
        hass.data.setdefault(HISTORY_KEY, {})[entry.entry_id] = history
        entry.async_on_unload(history.async_shutdown)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    loaded_with = _reload_key(entry)

    async def async_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
        if _reload_key(entry) != loaded_with:
            await hass.config_entries.async_reload(entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(async_updated))

    if client:
        entry.async_create_background_task(
            hass, async_compress_legacy(hass, coordinator.device_id),
            f"{DOMAIN} compress sleep report archives",
        )
        if history.state.get("status") == "never" and entry.data.get(CONF_IMPORT_HISTORY):
            # Ticked at setup: fetch the latest report and the chosen window.
            history.async_start(int(entry.data.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS)))
        else:
            history.async_resume_if_needed()
        if _opt(entry, CONF_AUTO_REPORT, DEFAULT_AUTO_REPORT):
            entry.async_on_unload(AutoReportFetcher(hass, coordinator).async_start())
    return True


def _reload_key(entry: ConfigEntry) -> tuple:
    """Everything a change of which needs a reload: all but our own marker."""
    data = {k: v for k, v in entry.data.items() if k != CONF_PUSH_SEEN}
    return (entry.title, data, dict(entry.options))


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    ir.async_delete_issue(hass, DOMAIN, push_target_issue_id(entry.entry_id))


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        clear_report(hass, entry.entry_id)
        hass.data[DOMAIN].pop(entry.entry_id, None)
        hass.data.get(HISTORY_KEY, {}).pop(entry.entry_id, None)
    return ok
