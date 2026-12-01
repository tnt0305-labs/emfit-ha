"""Live vitals sensors. Values blank when stale — a heart rate from five
minutes ago has no bearing on now."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EmfitQsCoordinator
from .entity import EmfitEntity


@dataclass(frozen=True, kw_only=True)
class EmfitSensorDescription(SensorEntityDescription):
    value_fn: Callable[[EmfitQsCoordinator], float | int | str | None]
    needs_cloud: bool = False  # HRV is computed in Emfit's cloud
    needs_local: bool = False  # fields only the local push carries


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
        needs_cloud=True,
    ),
    EmfitSensorDescription(
        key="sleep_state",
        translation_key="sleep_state",
        icon="mdi:sleep",
        value_fn=lambda c: c.sleep_state,
        needs_local=True,
    ),
    EmfitSensorDescription(
        key="heart_rate_status",
        translation_key="heart_rate_status",
        icon="mdi:heart-cog",
        value_fn=lambda c: c.heart_rate_status,
        needs_local=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: EmfitQsCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        EmfitSensor(c, d)
        for d in SENSORS
        if (c.has_cloud or not d.needs_cloud) and (c.has_local or not d.needs_local)
    )


class EmfitSensor(EmfitEntity, SensorEntity):
    def __init__(
        self, coordinator: EmfitQsCoordinator, description: EmfitSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description: EmfitSensorDescription = description

    @property
    def native_value(self) -> float | int | str | None:
        return self.entity_description.value_fn(self.coordinator)
