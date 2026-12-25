"""Diagnostics of a config entry, without the address."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import EkoRegionConfigEntry
from .const import (
    CONF_LOCALITY,
    CONF_MUNICIPALITY,
    CONF_MUNICIPALITY_NAME,
    CONF_STREET,
)

TO_REDACT = {CONF_LOCALITY, CONF_MUNICIPALITY, CONF_MUNICIPALITY_NAME, CONF_STREET, "name"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EkoRegionConfigEntry
) -> dict[str, Any]:
    """Return the settings and the parsed calendars."""
    return {
        "locations": [
            {
                "settings": async_redact_data(dict(coordinator.subentry.data), TO_REDACT),
                "last_update_success": coordinator.last_update_success,
                "data": coordinator.data.as_dict() if coordinator.has_data else None,
            }
            for coordinator in entry.runtime_data.coordinators.values()
        ]
    }
