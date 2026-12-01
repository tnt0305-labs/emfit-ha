"""Bed presence (local in_bed while that feed is alive, else cloud status),
plus the local-only intention-to-leave-bed flag."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EmfitQsCoordinator
from .entity import EmfitEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: EmfitQsCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = [EmfitPresenceSensor(c)]
    if c.has_local:
        entities.append(EmfitLeavingSensor(c))
    async_add_entities(entities)


class EmfitPresenceSensor(EmfitEntity, BinarySensorEntity):
    _attr_translation_key = "bed_presence"
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    def __init__(self, coordinator: EmfitQsCoordinator) -> None:
        super().__init__(coordinator, "bed_presence")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.is_present

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            **super().extra_state_attributes,
            "since_ms": self.coordinator.presence.get("fromMs"),
        }


class EmfitLeavingSensor(EmfitEntity, BinarySensorEntity):
    """The controller's intention_to_leave_bed. Measured on one device (Jul-Oct
    2026): most flags were followed by an exit within 10 min, median lead
    ~0.6 min, and only about a third of exits were flagged. A hint, not an
    early warning."""

    _attr_translation_key = "intention_to_leave_bed"

    def __init__(self, coordinator: EmfitQsCoordinator) -> None:
        super().__init__(coordinator, "intention_to_leave_bed")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.intention_to_leave_bed
