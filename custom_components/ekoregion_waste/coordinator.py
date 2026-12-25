"""Data update coordinator - one per configured location.

Eko-Region replaces a PDF with the next year's calendar in autumn, under the
same address. Every year that was read is therefore kept in storage, so the
rest of the current year does not vanish and the calendar works offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import EkoRegionClient, EkoRegionError, EkoRegionNotFoundError
from .const import (
    CONF_LOCALITY,
    CONF_MUNICIPALITY,
    CONF_PAGE,
    CONF_PROPERTY_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_STREET,
    CONF_VARIANT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    RETRY_INTERVAL,
    STORAGE_VERSION,
)
from .schedule_parser import (
    WASTE_TYPES,
    Pickup,
    Schedule,
    ScheduleParseError,
    parse_pdf,
)

if TYPE_CHECKING:
    from . import EkoRegionConfigEntry

_LOGGER = logging.getLogger(__name__)

ISSUE_NOT_FOUND = "location_not_found"
ISSUE_UNREADABLE = "calendar_unreadable"
ISSUE_WARNINGS = "calendar_warnings"
ISSUE_EXPIRED = "calendar_expired"
ISSUES = (ISSUE_NOT_FOUND, ISSUE_UNREADABLE, ISSUE_WARNINGS, ISSUE_EXPIRED)

CHANGE_NEW_YEAR = "new_year"
CHANGE_UPDATED = "updated"


@dataclass(slots=True)
class LocationData:
    """Everything known about one location."""

    years: dict[int, list[Pickup]] = field(default_factory=dict)
    url: str | None = None
    route: str | None = None
    detail: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    warnings: list[str] = field(default_factory=list)
    checked: datetime | None = None

    @property
    def pickups(self) -> list[Pickup]:
        """Return the collections of all years in order."""
        return [pickup for year in sorted(self.years) for pickup in self.years[year]]

    @property
    def wastes(self) -> list[str]:
        """Return the waste types that are ever collected."""
        present = {pickup.waste for pickup in self.pickups}
        return [waste for waste in WASTE_TYPES if waste in present]

    @property
    def valid_until(self) -> date | None:
        """Return the last day covered by a published calendar."""
        return date(max(self.years), 12, 31) if self.years else None

    def on_day(self, day: date) -> list[Pickup]:
        """Return the collections of a day, without multi-day bulky periods."""
        return [p for p in self.pickups if p.start == day and p.start == p.end]

    def next_pickups(self, today: date) -> list[Pickup]:
        """Return all collections of the next collection day."""
        upcoming = [p for p in self.pickups if p.start >= today and p.start == p.end]
        return [p for p in upcoming if p.start == upcoming[0].start]

    def next_of(self, waste: str, today: date) -> Pickup | None:
        """Return the next, or ongoing, collection of a waste type."""
        return next((p for p in self.pickups if p.waste == waste and p.end >= today), None)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for storage."""
        return {
            "years": {
                str(year): [
                    [p.start.isoformat(), p.waste, p.end.isoformat(), p.moved] for p in pickups
                ]
                for year, pickups in self.years.items()
            },
            "url": self.url,
            "route": self.route,
            "detail": self.detail,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "warnings": self.warnings,
            "checked": self.checked.isoformat() if self.checked else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LocationData:
        """Restore from storage."""
        return cls(
            years={
                int(year): [
                    Pickup(date.fromisoformat(start), waste, date.fromisoformat(end), moved)
                    for start, waste, end, moved in pickups
                ]
                for year, pickups in data["years"].items()
            },
            url=data["url"],
            route=data["route"],
            detail=data["detail"],
            etag=data["etag"],
            last_modified=data["last_modified"],
            warnings=data["warnings"],
            checked=datetime.fromisoformat(data["checked"]) if data["checked"] else None,
        )


@dataclass(frozen=True, slots=True)
class ScheduleChange:
    """A difference between the stored and the published calendar."""

    kind: str
    year: int
    added: list[Pickup]
    removed: list[Pickup]


class LocationStore:
    """Persist the data of all locations of a config entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize the store."""
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")
        self._data: dict[str, Any] = {}

    async def async_load(self, active: set[str]) -> None:
        """Load the data, forgetting deleted locations."""
        stored = await self._store.async_load() or {}
        self._data = {key: value for key, value in stored.items() if key in active}

    def get(self, key: str, location: str | None) -> LocationData | None:
        """Return the data of a subentry if it still is the same location."""
        item = self._data.get(key)
        if item is None or item["location"] != location:
            return None
        try:
            return LocationData.from_dict(item["data"])
        except (KeyError, TypeError, ValueError):
            _LOGGER.warning("Ignoring invalid stored data of %s", key)
            return None

    def set(self, key: str, location: str | None, data: LocationData) -> None:
        """Schedule saving the data of a subentry."""
        self._data[key] = {"location": location, "data": data.as_dict()}
        self._store.async_delay_save(lambda: self._data, 1)


def select_schedule(schedules: list[Schedule | None], variant: str | None, page: int) -> Schedule:
    """Return the page that belongs to a location."""
    available = [schedule for schedule in schedules if schedule is not None]
    if variant is not None:
        for schedule in available:
            if schedule.route == variant:
                return schedule
    if len(available) == 1:
        return available[0]
    if page < len(schedules) and (schedule := schedules[page]) is not None:
        return schedule
    raise ScheduleParseError(f"calendar {variant or page + 1} is not in the document")


class EkoRegionCoordinator(DataUpdateCoordinator[LocationData]):
    """Keep the calendar of one location up to date."""

    config_entry: EkoRegionConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: EkoRegionConfigEntry,
        subentry: ConfigSubentry,
        client: EkoRegionClient,
        store: LocationStore,
    ) -> None:
        """Initialize the coordinator with the stored calendar."""
        self.subentry = subentry
        self.location_name = subentry.title
        self.change: ScheduleChange | None = None
        self._client = client
        self._store = store
        self._interval = timedelta(
            hours=subentry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {subentry.title}",
            update_interval=self._interval,
        )
        stored = store.get(subentry.subentry_id, subentry.unique_id)
        if stored is not None:
            self.data = stored

    @property
    def has_data(self) -> bool:
        """Return True when any calendar is known, even if the site is down."""
        return self.data is not None

    async def _async_update_data(self) -> LocationData:
        """Check the website and merge a changed calendar."""
        self.update_interval = RETRY_INTERVAL
        location = self.subentry.data
        old = self.data or LocationData()
        self._update_expired_issue(old)
        try:
            url = await self._client.async_find_document(
                location[CONF_MUNICIPALITY],
                location[CONF_LOCALITY],
                location.get(CONF_STREET),
                location[CONF_PROPERTY_TYPE],
            )
            same = url == old.url and bool(old.years)
            document = await self._client.async_get_document(
                url, old.etag if same else None, old.last_modified if same else None
            )
        except EkoRegionNotFoundError as err:
            self._set_issue(ISSUE_NOT_FOUND, True)
            raise UpdateFailed(str(err)) from err
        except EkoRegionError as err:
            raise UpdateFailed(str(err)) from err
        self._set_issue(ISSUE_NOT_FOUND, False)

        if document is None:
            old.checked = dt_util.utcnow()
            data = old
        else:
            try:
                schedules = await self.hass.async_add_executor_job(parse_pdf, document.content)
                schedule = select_schedule(
                    schedules, location.get(CONF_VARIANT), location.get(CONF_PAGE, 0)
                )
            except ScheduleParseError as err:
                self._set_issue(ISSUE_UNREADABLE, True, url=url)
                raise UpdateFailed(f"Cannot read {url}: {err}") from err
            data = self._merge(old, schedule)
            data.url = url
            data.etag = document.etag
            data.last_modified = document.last_modified

        self._set_issue(ISSUE_UNREADABLE, False)
        self._set_issue(
            ISSUE_WARNINGS,
            bool(data.warnings),
            url=url,
            details="\n".join(f"- {warning}" for warning in data.warnings[:10]),
        )
        self._update_expired_issue(data)
        self._store.set(self.subentry.subentry_id, self.subentry.unique_id, data)
        self.update_interval = self._interval
        return data

    def _merge(self, old: LocationData, schedule: Schedule) -> LocationData:
        """Replace one year and note what changed."""
        today = dt_util.now().date()
        years = {year: p for year, p in old.years.items() if year >= today.year - 1}
        previous = years.get(schedule.year)
        years[schedule.year] = schedule.pickups
        if previous is None:
            if old.years:
                self.change = ScheduleChange(CHANGE_NEW_YEAR, schedule.year, schedule.pickups, [])
        else:
            added = sorted(set(schedule.pickups) - set(previous))
            removed = sorted(set(previous) - set(schedule.pickups))
            if added or removed:
                self.change = ScheduleChange(CHANGE_UPDATED, schedule.year, added, removed)
        return LocationData(
            years=years,
            route=schedule.route,
            detail=schedule.detail,
            warnings=schedule.warnings,
            checked=dt_util.utcnow(),
        )

    def _update_expired_issue(self, data: LocationData) -> None:
        """Tell the user when the new year has no calendar yet."""
        year = dt_util.now().year
        self._set_issue(ISSUE_EXPIRED, bool(data.years) and max(data.years) < year, year=str(year))

    def _set_issue(self, key: str, active: bool, **placeholders: str) -> None:
        issue_id = f"{key}_{self.subentry.subentry_id}"
        if not active:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=key,
            translation_placeholders={"location": self.location_name, **placeholders},
        )
