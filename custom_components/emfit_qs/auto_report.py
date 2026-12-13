"""Fetch the latest sleep report on its own after each bed exit.

Emfit usually processes a sleep period within a few minutes of a detected
bed exit, and its HRV values can complete later than the rest. A return
to bed within 20 minutes is added to the same period, which Emfit
processes again after the next bed exit. So: after each bed exit, fetch
at each delay in AUTO_REPORT_DELAYS_S; if bed presence returns first,
cancel what is left (the next bed exit starts over). At most
len(AUTO_REPORT_DELAYS_S) requests per bed exit, through the same action
as the dashboard's Fetch button.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

from .const import AUTO_REPORT_DELAYS_S, DOMAIN
from .services import SERVICE_FETCH_SLEEP_REPORT

_LOGGER = logging.getLogger(__name__)


class AutoReportFetcher:
    """Watches the coordinator's bed presence; schedules report fetches."""

    def __init__(self, hass: HomeAssistant, coordinator: Any) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._was_present: bool | None = None
        self._pending: list[CALLBACK_TYPE] = []

    @callback
    def async_start(self) -> Callable[[], None]:
        remove = self.coordinator.async_add_listener(self._on_update)

        @callback
        def _stop() -> None:
            remove()
            self._cancel()

        return _stop

    @callback
    def _cancel(self) -> None:
        for cancel in self._pending:
            cancel()
        self._pending.clear()

    @callback
    def _on_update(self) -> None:
        present = self.coordinator.is_present
        if present is None:
            return
        was, self._was_present = self._was_present, present
        if present:
            self._cancel()
        elif was:  # in bed -> not detected: a bed exit
            self._cancel()
            self._pending = [
                async_call_later(self.hass, delay, self._fetch)
                for delay in AUTO_REPORT_DELAYS_S
            ]

    async def _fetch(self, _now: datetime) -> None:
        try:
            await self.hass.services.async_call(
                DOMAIN,
                SERVICE_FETCH_SLEEP_REPORT,
                {"config_entry_id": self.coordinator.entry.entry_id},
                blocking=True,
            )
        except HomeAssistantError as err:
            # Includes "a fetch is already running". The next bed exit, or
            # the Fetch button, tries again.
            _LOGGER.info("Automatic sleep report fetch skipped: %s", err)
