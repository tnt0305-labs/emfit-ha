"""Live vitals sensors. Values blank when stale — a heart rate from five
minutes ago has no bearing on now."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .coordinator import EmfitQsCoordinator
from .entity import EmfitEntity
from .history import get_history, history_signal
from .report_state import (
    EVENT_REPORT_UPDATED,
    get_report,
    load_latest_report,
    publish_report,
)
from .sleep_report import ReportValidationError

_LOGGER = logging.getLogger(__name__)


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


@dataclass(frozen=True, kw_only=True)
class EmfitReportSensorDescription(SensorEntityDescription):
    source_key: str
    divisor: int = 1
    decimals: int = 2


# API field, English display name, icon, displayed unit, divisor, decimals.
# Duration fields in the API are SECONDS. Other fields retain the cloud value.
_REPORT_METRICS: tuple[tuple[str, str, str, str | None, int, int], ...] = (
    ("time_duration", "Period duration", "mdi:clock-outline", "h", 3600, 2),
    ("sleep_duration", "Sleep duration", "mdi:sleep", "h", 3600, 2),
    ("sleep_onset_duration", "Sleep onset latency", "mdi:timer-outline", "min", 60, 1),
    ("sleep_awakenings", "Awakenings", "mdi:alarm", None, 1, 0),
    ("time_in_bed_duration", "Time in bed", "mdi:bed", "h", 3600, 2),
    ("sleep_efficiency", "Sleep efficiency", "mdi:percent", "%", 1, 0),
    ("sleep_score", "Sleep score", "mdi:star-outline", None, 1, 0),
    ("sleep_score_2", "Sleep score 2 (Emfit)", "mdi:star-half-full", None, 1, 0),
    ("bed_exit_count", "Bed exits", "mdi:bed-empty", None, 1, 0),
    ("bed_exit_duration", "Time out of bed", "mdi:timer-outline", "min", 60, 1),
    ("tossnturn_count", "Tosses and turns", "mdi:rotate-3d", None, 1, 0),
    ("hrv_rmssd_morning", "Morning HRV (RMSSD)", "mdi:heart-pulse", "ms", 1, 1),
    ("hrv_rmssd_evening", "Evening HRV (RMSSD)", "mdi:heart-pulse", "ms", 1, 1),
    ("hrv_recovery_total", "HRV recovery total", "mdi:heart", None, 1, 1),
    ("hrv_recovery_ratio", "HRV recovery ratio", "mdi:heart", None, 1, 2),
    ("hrv_recovery_rate", "HRV recovery rate", "mdi:heart", None, 1, 2),
    ("hrv_recovery_integrated", "HRV recovery integrated", "mdi:heart", None, 1, 1),
    ("hrv_lf", "HRV LF", "mdi:chart-line", "%", 1, 0),
    ("hrv_hf", "HRV HF", "mdi:chart-line", "%", 1, 0),
    ("hrv_qual1", "HRV quality 1", "mdi:check-circle-outline", None, 1, 0),
    ("hrv_qual2", "HRV quality 2", "mdi:check-circle-outline", None, 1, 0),
    ("sleep_class_awake_duration", "Awake duration", "mdi:eye-outline", "h", 3600, 2),
    ("sleep_class_awake_percent", "Awake percentage", "mdi:eye-outline", "%", 1, 0),
    ("sleep_class_light_duration", "Light sleep duration", "mdi:weather-night", "h", 3600, 2),
    ("sleep_class_light_percent", "Light sleep percentage", "mdi:weather-night", "%", 1, 0),
    ("sleep_class_deep_duration", "Deep sleep duration", "mdi:weather-night", "h", 3600, 2),
    ("sleep_class_deep_percent", "Deep sleep percentage", "mdi:weather-night", "%", 1, 0),
    ("sleep_class_rem_duration", "REM sleep duration", "mdi:brain", "h", 3600, 2),
    ("sleep_class_rem_percent", "REM sleep percentage", "mdi:brain", "%", 1, 0),
    ("measured_hr_avg", "Night heart rate average", "mdi:heart-pulse", "bpm", 1, 0),
    ("measured_hr_min", "Night heart rate minimum", "mdi:heart-pulse", "bpm", 1, 0),
    ("measured_hr_max", "Night heart rate maximum", "mdi:heart-pulse", "bpm", 1, 0),
    ("measured_rr_avg", "Night respiration rate average", "mdi:lungs", "br/min", 1, 0),
    ("measured_rr_min", "Night respiration rate minimum", "mdi:lungs", "br/min", 1, 0),
    ("measured_rr_max", "Night respiration rate maximum", "mdi:lungs", "br/min", 1, 0),
    ("measured_activity_avg", "Night activity average", "mdi:motion-sensor", None, 1, 0),
    ("measured_activity_min", "Night activity minimum", "mdi:motion-sensor", None, 1, 0),
    ("measured_activity_max", "Night activity maximum", "mdi:motion-sensor", None, 1, 0),
    ("measured_rmssd_avg", "Night HRV (RMSSD) average", "mdi:heart-flash", "ms", 1, 1),
    ("measured_rmssd_min", "Night HRV (RMSSD) minimum", "mdi:heart-flash", "ms", 1, 1),
    ("measured_rmssd_max", "Night HRV (RMSSD) maximum", "mdi:heart-flash", "ms", 1, 1),
)

REPORT_SENSORS: tuple[EmfitReportSensorDescription, ...] = tuple(
    EmfitReportSensorDescription(
        key=f"sleep_report_{source_key}",
        source_key=source_key,
        name=name,
        icon=icon,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
        divisor=divisor,
        decimals=decimals,
    )
    for source_key, name, icon, unit, divisor, decimals in _REPORT_METRICS
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    c: EmfitQsCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        EmfitSensor(c, d)
        for d in SENSORS
        if (c.has_cloud or not d.needs_cloud) and (c.has_local or not d.needs_local)
    ]
    if c.has_cloud:
        try:
            last_report = await hass.async_add_executor_job(
                load_latest_report, hass.config.config_dir, c.device_id
            )
        except (OSError, ReportValidationError) as err:
            _LOGGER.warning("Could not restore Emfit sleep report: %s", err)
            last_report = None
        if last_report is not None:
            publish_report(hass, entry.entry_id, last_report)
        entities.extend(EmfitReportSensor(c, d) for d in REPORT_SENSORS)
        entities.append(EmfitHistorySensor(c))
    async_add_entities(entities)


class EmfitHistorySensor(SensorEntity):
    """Progress of the one-time sleep history import (diagnostic)."""

    _attr_has_entity_name = True
    _attr_translation_key = "history_import"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["never", "running", "paused", "stopped", "done"]
    _attr_icon = "mdi:cloud-download-outline"
    _attr_should_poll = False

    def __init__(self, coordinator: EmfitQsCoordinator) -> None:
        self._entry_id = coordinator.entry.entry_id
        self._attr_unique_id = f"{coordinator.device_id}_history_import"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            name=f"Emfit QS {coordinator.device_id}",
            manufacturer="Emfit",
            model="QS",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, history_signal(self._entry_id), self.async_write_ha_state
            )
        )

    @property
    def _state(self) -> dict[str, Any]:
        job = get_history(self.hass, self._entry_id)
        return job.state if job else {}

    @property
    def native_value(self) -> str | None:
        status = self._state.get("status")
        return status if status in self._attr_options else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._state
        return {k: s.get(k) for k in (
            "days", "total", "done", "saved", "skipped", "failed",
            "statistics", "message", "updated",
        ) if k in s}


class EmfitSensor(EmfitEntity, SensorEntity):
    def __init__(
        self, coordinator: EmfitQsCoordinator, description: EmfitSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description: EmfitSensorDescription = description

    @property
    def native_value(self) -> float | int | str | None:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = dict(super().extra_state_attributes)
        if self.entity_description.key == "rmssd":
            # HRV arrives minutes late and is held across epochs Emfit sent
            # without a value: say which moment the number belongs to.
            at = self.coordinator.rmssd_measured_at
            attrs["measured_at"] = at.isoformat() if at else None
        return attrs


class EmfitReportSensor(SensorEntity):
    """One last-captured nightly value, independent of live-poll availability."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: EmfitQsCoordinator,
        description: EmfitReportSensorDescription,
    ) -> None:
        self.entity_description = description
        self._attr_name = description.name
        self._entry_id = coordinator.entry.entry_id
        self._attr_unique_id = f"{coordinator.device_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            name=f"Emfit QS {coordinator.device_id}",
            manufacturer="Emfit",
            model="QS",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.hass.bus.async_listen(EVENT_REPORT_UPDATED, self._report_updated)
        )

    @callback
    def _report_updated(self, event: Event) -> None:
        if event.data.get("entry_id") == self._entry_id:
            self.async_write_ha_state()

    @property
    def native_value(self) -> float | int | None:
        report = get_report(self.hass, self._entry_id)
        if not report:
            return None
        value = report.get("scalars", {}).get(self.entity_description.source_key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        divisor = self.entity_description.divisor
        if divisor != 1:
            return round(value / divisor, self.entity_description.decimals)
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        report = get_report(self.hass, self._entry_id)
        if not report:
            return {}
        period = report.get("period", {})
        return {
            "cloud_field": self.entity_description.source_key,
            "period_id": report.get("period_id"),
            "from_utc": period.get("from_utc"),
            "to_utc": period.get("to_utc"),
            "fetched_at_utc": report.get("fetched_at_utc"),
        }
