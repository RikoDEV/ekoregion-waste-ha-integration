"""Shared behaviour of the location entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BASE_URL, DOMAIN, MANUFACTURER, MODEL
from .coordinator import EkoRegionCoordinator


class EkoRegionEntity(CoordinatorEntity[EkoRegionCoordinator]):
    """Entity of one location."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: EkoRegionCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        subentry_id = coordinator.subentry.subentry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{subentry_id}_{key}"
        data = coordinator.data
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry_id)},
            name=coordinator.location_name,
            manufacturer=MANUFACTURER,
            model=MODEL,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=(data.url if data else None) or BASE_URL,
        )

    @property
    def available(self) -> bool:
        """A known calendar stays valid while the website is down."""
        return self.coordinator.has_data
