"""Calendar with the waste collections of a location."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EkoRegionConfigEntry
from .const import CONF_LOCALITY, CONF_STREET, DOMAIN
from .coordinator import EkoRegionCoordinator
from .entity import EkoRegionEntity
from .schedule_parser import Pickup

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EkoRegionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one calendar per location."""
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        async_add_entities(
            [EkoRegionCalendar(coordinator, entry.runtime_data.waste_names)],
            config_subentry_id=subentry_id,
        )


class EkoRegionCalendar(EkoRegionEntity, CalendarEntity):
    """All-day events, one per waste type."""

    def __init__(self, coordinator: EkoRegionCoordinator, waste_names: dict[str, str]) -> None:
        """Initialize the calendar."""
        super().__init__(coordinator, "schedule")
        self._waste_names = waste_names

    def _event(self, pickup: Pickup) -> CalendarEvent:
        data = self.coordinator.data
        location = self.coordinator.subentry.data
        address = ", ".join(
            part for part in (location[CONF_LOCALITY], location.get(CONF_STREET)) if part
        )
        return CalendarEvent(
            start=pickup.start,
            end=pickup.end + timedelta(days=1),
            summary=self._waste_names[pickup.waste],
            description="\n".join(part for part in (data.route, data.detail) if part) or None,
            location=address,
            uid=f"{pickup.start.isoformat()}-{pickup.waste}-"
            f"{self.coordinator.subentry.subentry_id}@{DOMAIN}",
        )

    @property
    def event(self) -> CalendarEvent | None:
        """Return the current or next collection."""
        # The base class reads this even while the entity is unavailable.
        if not self.coordinator.has_data:
            return None
        today = dt_util.now().date()
        # An ongoing bulky waste period must not hide the regular collections.
        upcoming = [p for p in self.coordinator.data.pickups if p.end >= today]
        if not upcoming:
            return None
        return self._event(min(upcoming, key=lambda p: (max(p.start, today), p.end)))

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the collections between two moments."""
        if not self.coordinator.has_data:
            return []
        events = [self._event(pickup) for pickup in self.coordinator.data.pickups]
        return [
            event
            for event in events
            if event.start_datetime_local < end_date and event.end_datetime_local > start_date
        ]
