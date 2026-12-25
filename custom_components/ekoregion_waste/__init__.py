"""The Eko-Region Waste Calendar integration.

One config entry represents the eko-region.pl website. Every address is a
``location`` subentry of that entry, so any number of them can be added from
the integration page ("Add location").
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations

from .api import EkoRegionClient
from .const import DOMAIN, STORAGE_VERSION, SUBENTRY_LOCATION
from .coordinator import ISSUES, EkoRegionCoordinator, LocationStore
from .schedule_parser import WASTE_TYPES

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.EVENT,
    Platform.SENSOR,
]


@dataclass
class EkoRegionRuntimeData:
    """Runtime data of a config entry."""

    coordinators: dict[str, EkoRegionCoordinator]  # subentry_id -> coordinator
    waste_names: dict[str, str]  # waste type -> name in the language of the system


type EkoRegionConfigEntry = ConfigEntry[EkoRegionRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: EkoRegionConfigEntry) -> bool:
    """Set up the integration from a config entry."""
    active = _active_keys(entry)
    client = EkoRegionClient(async_get_clientsession(hass))
    store = LocationStore(hass, entry.entry_id)
    await store.async_load(active)

    coordinators = {
        subentry_id: EkoRegionCoordinator(hass, entry, entry.subentries[subentry_id], client, store)
        for subentry_id in active
    }
    # Only a location without a stored calendar delays the start. A failure is
    # not fatal: async_refresh() never raises and the other locations go on.
    stored = [c for c in coordinators.values() if c.has_data]
    await asyncio.gather(*(c.async_refresh() for c in coordinators.values() if not c.has_data))

    entry.runtime_data = EkoRegionRuntimeData(
        coordinators=coordinators, waste_names=await _async_waste_names(hass)
    )
    _async_remove_leftovers(hass, entry, active)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_change))

    @callback
    def _new_day(_now: datetime) -> None:
        """Everything relative to today changes at midnight."""
        for coordinator in coordinators.values():
            coordinator.async_update_listeners()

    entry.async_on_unload(async_track_time_change(hass, _new_day, hour=0, minute=0, second=0))

    for coordinator in stored:
        entry.async_create_background_task(hass, coordinator.async_refresh(), f"{DOMAIN} refresh")
    return True


async def _async_waste_names(hass: HomeAssistant) -> dict[str, str]:
    """Return translated waste names for events and notifications."""
    translations = await async_get_translations(hass, hass.config.language, "entity", {DOMAIN})
    prefix = f"component.{DOMAIN}.entity.calendar.schedule.state_attributes.waste.state"
    return {waste: translations.get(f"{prefix}.{waste}", waste) for waste in WASTE_TYPES}


async def _async_reload_on_change(hass: HomeAssistant, entry: EkoRegionConfigEntry) -> None:
    """Reload when a location is added, changed or removed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EkoRegionConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: EkoRegionConfigEntry) -> None:
    """Delete the stored calendars and the repair issues."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
    _async_delete_issues(hass, set())


def _active_keys(entry: EkoRegionConfigEntry) -> set[str]:
    """Return the subentry IDs of the configured locations."""
    return {
        subentry_id
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_LOCATION
    }


def _device_keys(device: dr.DeviceEntry) -> set[str]:
    return {ident[1] for ident in device.identifiers if ident[0] == DOMAIN}


@callback
def _async_delete_issues(hass: HomeAssistant, active: set[str]) -> None:
    keep = {f"{issue}_{key}" for issue in ISSUES for key in active}
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == DOMAIN and issue_id not in keep:
            ir.async_delete_issue(hass, DOMAIN, issue_id)


@callback
def _async_remove_leftovers(
    hass: HomeAssistant, entry: EkoRegionConfigEntry, active: set[str]
) -> None:
    """Remove devices and issues of locations that were deleted."""
    _async_delete_issues(hass, active)
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        keys = _device_keys(device)
        if keys and not keys & active:
            registry.async_remove_device(device.id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: EkoRegionConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Let the user delete a location from its device page.

    The subentry has to go too, or the next reload would create the device
    again. It is removed on the next loop iteration, after Home Assistant has
    finished detaching the device from this entry.
    """
    keys = _device_keys(device_entry) & _active_keys(entry)

    def _remove_subentries() -> None:
        for key in keys:
            hass.config_entries.async_remove_subentry(entry, key)

    hass.loop.call_soon(_remove_subentries)
    return True
