"""Binary sensors that tell if anything is collected today or tomorrow."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EkoRegionConfigEntry
from .coordinator import EkoRegionCoordinator
from .entity import EkoRegionEntity
from .schedule_parser import Pickup

PARALLEL_UPDATES = 0

DAYS = {"pickup_today": 0, "pickup_tomorrow": 1}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EkoRegionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the binary sensors."""
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        async_add_entities(
            [PickupSensor(coordinator, key, entry.runtime_data.waste_names) for key in DAYS],
            config_subentry_id=subentry_id,
        )


class PickupSensor(EkoRegionEntity, BinarySensorEntity):
    """On when waste is collected on the given day."""

    def __init__(self, coordinator: EkoRegionCoordinator, key: str, names: dict[str, str]) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, key)
        self._offset = timedelta(days=DAYS[key])
        self._names = names

    def _pickups(self) -> list[Pickup]:
        return self.coordinator.data.on_day(dt_util.now().date() + self._offset)

    @property
    def is_on(self) -> bool:
        """Return True when there is a collection."""
        return bool(self._pickups())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return what is collected, ready for a notification."""
        pickups = self._pickups()
        return {
            "waste_types": [pickup.waste for pickup in pickups],
            "waste_names": [self._names[pickup.waste] for pickup in pickups],
        }
