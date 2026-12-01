"""Live vitals sensors. Values blank when the reading is stale (>180 s) —
a heart rate from five minutes ago has no bearing on now."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Callable

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import EmfitQsCoordinator


@dataclass(frozen=True, kw_only=True)
class EmfitSensorDescription(SensorEntityDescription):
    value_fn: Callable[[EmfitQsCoordinator], float | int | None]


SENSORS: tuple[EmfitSensorDescription, ...] = (
    EmfitSensorDescription(
        key="heart_rate",
        translation_key="heart_rate",
        native_unit_of_measurement="bpm",
        icon="mdi:heart-pulse",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.heart_rate,
    ),
    EmfitSensorDescription(
        key="respiratory_rate",
        translation_key="respiratory_rate",
        native_unit_of_measurement="br/min",
        icon="mdi:lungs",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.respiratory_rate,
    ),
    EmfitSensorDescription(
        key="activity",
        translation_key="activity",
        icon="mdi:motion-sensor",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.activity,
    ),
    EmfitSensorDescription(
        key="rmssd",
        translation_key="rmssd",
        native_unit_of_measurement="ms",
        icon="mdi:heart-flash",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.rmssd,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: EmfitQsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(EmfitSensor(coordinator, d) for d in SENSORS)


class EmfitSensor(CoordinatorEntity[EmfitQsCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: EmfitQsCoordinator, description: EmfitSensorDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description: EmfitSensorDescription = description
        self._attr_unique_id = f"{coordinator.device_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            name=f"Emfit QS {coordinator.device_id}",
            manufacturer="Emfit",
            model="QS",
        )

    @property
    def native_value(self) -> float | int | None:
        return self.entity_description.value_fn(self.coordinator)
