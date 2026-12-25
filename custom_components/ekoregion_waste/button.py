"""Button that checks the website right away."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EkoRegionConfigEntry
from .coordinator import EkoRegionCoordinator
from .entity import EkoRegionEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EkoRegionConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the buttons."""
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        async_add_entities([RefreshButton(coordinator)], config_subentry_id=subentry_id)


class RefreshButton(EkoRegionEntity, ButtonEntity):
    """Check for a changed calendar."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: EkoRegionCoordinator) -> None:
        """Initialize the button."""
        super().__init__(coordinator, "refresh")

    @property
    def available(self) -> bool:
        """Allow a retry while there is no data."""
        return True

    async def async_press(self) -> None:
        """Handle the press."""
        await self.coordinator.async_request_refresh()
