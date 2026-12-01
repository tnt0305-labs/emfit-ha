"""Bed presence binary sensor (from /device/status)."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import EmfitQsCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: EmfitQsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([EmfitPresenceSensor(coordinator)])


class EmfitPresenceSensor(CoordinatorEntity[EmfitQsCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "bed_presence"
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    def __init__(self, coordinator: EmfitQsCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.device_id}_bed_presence"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            name=f"Emfit QS {coordinator.device_id}",
            manufacturer="Emfit",
            model="QS",
        )

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.is_present

    @property
    def extra_state_attributes(self) -> dict:
        return {"since_ms": self.coordinator.presence.get("fromMs")}
