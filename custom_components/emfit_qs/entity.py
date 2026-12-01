"""Base entity: one device per mat, available while either feed is, and a
`source` attribute naming the feed (cloud | local) behind the current value."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import EmfitQsCoordinator


class EmfitEntity(CoordinatorEntity[EmfitQsCoordinator]):
    _attr_has_entity_name = True
    _source_key: str = ""

    def __init__(self, coordinator: EmfitQsCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._source_key = key
        self._attr_unique_id = f"{coordinator.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            name=f"Emfit QS {coordinator.device_id}",
            manufacturer="Emfit",
            model="QS",
        )

    @property
    def available(self) -> bool:
        return self.coordinator.available

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"source": self.coordinator.source_of(self._source_key)}
