"""Event fired when Eko-Region publishes or changes a calendar."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EkoRegionConfigEntry
from .coordinator import CHANGE_NEW_YEAR, CHANGE_UPDATED, EkoRegionCoordinator
from .entity import EkoRegionEntity
from .schedule_parser import Pickup

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EkoRegionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the event entities."""
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        async_add_entities([ScheduleChangeEvent(coordinator)], config_subentry_id=subentry_id)


def _describe(pickups: list[Pickup]) -> list[str]:
    return [f"{pickup.start.isoformat()} {pickup.waste}" for pickup in pickups]


class ScheduleChangeEvent(EkoRegionEntity, EventEntity):
    """Reports a new or a corrected calendar."""

    _attr_event_types = [CHANGE_NEW_YEAR, CHANGE_UPDATED]

    def __init__(self, coordinator: EkoRegionCoordinator) -> None:
        """Initialize the event entity."""
        super().__init__(coordinator, "schedule_change")

    async def async_added_to_hass(self) -> None:
        """Report a change that was found before the entity existed."""
        await super().async_added_to_hass()
        self._process_change()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._process_change()
        super()._handle_coordinator_update()

    @callback
    def _process_change(self) -> None:
        change, self.coordinator.change = self.coordinator.change, None
        if change is None:
            return
        attributes: dict[str, int | list[str]] = {"year": change.year}
        if change.kind == CHANGE_UPDATED:
            attributes["added"] = _describe(change.added)
            attributes["removed"] = _describe(change.removed)
        self._trigger_event(change.kind, attributes)
