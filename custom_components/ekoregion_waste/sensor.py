"""Sensors with the upcoming collections."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EkoRegionConfigEntry
from .const import DOMAIN
from .coordinator import EkoRegionCoordinator, LocationData
from .entity import EkoRegionEntity
from .schedule_parser import WASTE_TYPES

PARALLEL_UPDATES = 0

type Names = dict[str, str]


def _next_date(data: LocationData, today: date, _names: Names) -> date | None:
    pickups = data.next_pickups(today)
    return pickups[0].start if pickups else None


def _next_days(data: LocationData, today: date, _names: Names) -> int | None:
    pickups = data.next_pickups(today)
    return (pickups[0].start - today).days if pickups else None


def _next_names(data: LocationData, today: date, names: Names) -> str | None:
    return ", ".join(names[p.waste] for p in data.next_pickups(today)) or None


def _next_attributes(data: LocationData, today: date) -> dict[str, Any]:
    return {"waste_types": [p.waste for p in data.next_pickups(today)]}


@dataclass(frozen=True, kw_only=True)
class EkoRegionSensorDescription(SensorEntityDescription):
    """Describes a sensor of a location."""

    value_fn: Callable[[LocationData, date, Names], date | datetime | int | str | None]
    attributes_fn: Callable[[LocationData, date], dict[str, Any]] | None = None


SENSORS: tuple[EkoRegionSensorDescription, ...] = (
    EkoRegionSensorDescription(
        key="next_pickup",
        device_class=SensorDeviceClass.DATE,
        value_fn=_next_date,
        attributes_fn=_next_attributes,
    ),
    EkoRegionSensorDescription(
        key="next_pickup_waste",
        value_fn=_next_names,
        attributes_fn=_next_attributes,
    ),
    EkoRegionSensorDescription(
        key="days_to_pickup",
        native_unit_of_measurement=UnitOfTime.DAYS,
        value_fn=_next_days,
    ),
    EkoRegionSensorDescription(
        key="valid_until",
        device_class=SensorDeviceClass.DATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _today, _names: data.valid_until,
    ),
    EkoRegionSensorDescription(
        key="last_check",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _today, _names: data.checked,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EkoRegionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors; a waste type gets one once it is in the calendar."""
    names = entry.runtime_data.waste_names
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        async_add_entities(
            [EkoRegionSensor(coordinator, description, names) for description in SENSORS],
            config_subentry_id=subentry_id,
        )
        if coordinator.has_data:
            _async_remove_unused(hass, coordinator)
        known: set[str] = set()

        @callback
        def _add_wastes(
            coordinator: EkoRegionCoordinator = coordinator,
            subentry_id: str = subentry_id,
            known: set[str] = known,
        ) -> None:
            if not coordinator.has_data:
                return
            new = [waste for waste in coordinator.data.wastes if waste not in known]
            known.update(new)
            if new:
                async_add_entities(
                    [WasteSensor(coordinator, waste) for waste in new],
                    config_subentry_id=subentry_id,
                )

        entry.async_on_unload(coordinator.async_add_listener(_add_wastes))
        _add_wastes()


@callback
def _async_remove_unused(hass: HomeAssistant, coordinator: EkoRegionCoordinator) -> None:
    """Remove sensors of waste types that a reconfigured location does not have."""
    registry = er.async_get(hass)
    for waste in set(WASTE_TYPES) - set(coordinator.data.wastes):
        unique_id = f"{coordinator.subentry.subentry_id}_next_{waste}"
        if entity_id := registry.async_get_entity_id("sensor", DOMAIN, unique_id):
            registry.async_remove(entity_id)


class EkoRegionSensor(EkoRegionEntity, SensorEntity):
    """A value calculated from the whole calendar."""

    entity_description: EkoRegionSensorDescription

    def __init__(
        self,
        coordinator: EkoRegionCoordinator,
        description: EkoRegionSensorDescription,
        names: Names,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._names = names

    @property
    def native_value(self) -> date | datetime | int | str | None:
        """Return the value for today."""
        return self.entity_description.value_fn(
            self.coordinator.data, dt_util.now().date(), self._names
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the waste types."""
        if self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(self.coordinator.data, dt_util.now().date())


class WasteSensor(EkoRegionEntity, SensorEntity):
    """The next collection of one waste type."""

    _attr_device_class = SensorDeviceClass.DATE

    def __init__(self, coordinator: EkoRegionCoordinator, waste: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, f"next_{waste}")
        self._waste = waste

    @property
    def native_value(self) -> date | None:
        """Return the date of the next collection."""
        pickup = self.coordinator.data.next_of(self._waste, dt_util.now().date())
        return pickup.start if pickup else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return details of the next collection."""
        today = dt_util.now().date()
        pickup = self.coordinator.data.next_of(self._waste, today)
        if pickup is None:
            return None
        return {
            "days": max((pickup.start - today).days, 0),
            "end_date": pickup.end.isoformat(),
            "moved": pickup.moved,
        }
