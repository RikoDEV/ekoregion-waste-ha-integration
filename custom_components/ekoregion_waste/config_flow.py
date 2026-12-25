"""Config flow: the website entry plus one subentry per location.

The first location and all following ones go through the same steps:
municipality, locality, street, property type, calendar variant and settings.
Steps with only one possible answer are skipped.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EkoRegionClient, EkoRegionError
from .const import (
    CONF_LOCALITY,
    CONF_MUNICIPALITY,
    CONF_MUNICIPALITY_NAME,
    CONF_PAGE,
    CONF_PROPERTY_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_STREET,
    CONF_VARIANT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    SUBENTRY_LOCATION,
)
from .schedule_parser import Schedule, ScheduleParseError, parse_pdf
from .site_parser import Place


def _select(
    options: list[selector.SelectOptionDict], translation_key: str | None = None
) -> selector.SelectSelector:
    config = selector.SelectSelectorConfig(
        options=options, mode=selector.SelectSelectorMode.DROPDOWN
    )
    if translation_key:
        config["translation_key"] = translation_key
    return selector.SelectSelector(config)


def _names(places: list[Place]) -> list[selector.SelectOptionDict]:
    return [selector.SelectOptionDict(value=p.name, label=p.name) for p in places]


def _variant_label(index: int, schedule: Schedule) -> str:
    parts = [schedule.route or f"#{index + 1}", schedule.detail]
    return " - ".join(part for part in parts if part)


class _LocationSteps:
    """The steps shared by the config flow and the subentry flow."""

    _client: EkoRegionClient | None = None
    _municipalities: dict[str, tuple[str, str]]
    _places: list[Place]
    _streets: list[Place]
    _place: Place
    _schedules: list[Schedule | None]
    _data: dict[str, Any]

    @property
    def _defaults(self) -> dict[str, Any]:
        """Return the settings of the location that is being reconfigured."""
        return {}

    def _is_duplicate(self, unique_id: str) -> bool:
        """Return True when the location has already been added."""
        return False

    def _finish(self, title: str, unique_id: str) -> Any:
        """Save the location."""
        raise NotImplementedError

    def _get_client(self) -> EkoRegionClient:
        if self._client is None:
            self._client = EkoRegionClient(async_get_clientsession(self.hass))  # type: ignore[attr-defined]
        return self._client

    def _form(
        self,
        step_id: str,
        key: str,
        field_selector: selector.SelectSelector,
        errors: dict[str, str] | None = None,
        placeholders: dict[str, str] | None = None,
    ) -> Any:
        """Show a form with one question."""
        options = {option["value"] for option in field_selector.config["options"]}
        default = self._defaults.get(key)
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        key,
                        description={"suggested_value": default if default in options else None},
                    ): field_selector
                }
            ),
            errors=errors or {},
            description_placeholders=placeholders,
        )

    async def _async_municipality_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> Any:
        """Choose the municipality."""
        try:
            self._municipalities = await self._get_client().async_get_municipalities()
        except EkoRegionError:
            return self.async_abort(reason="cannot_connect")  # type: ignore[attr-defined]

        errors: dict[str, str] = {}
        if user_input is not None:
            slug = user_input[CONF_MUNICIPALITY]
            name, url = self._municipalities[slug]
            try:
                self._places = await self._get_client().async_get_places(url)
            except EkoRegionError:
                errors["base"] = "cannot_connect"
            else:
                if self._places:
                    self._data = {CONF_MUNICIPALITY: slug, CONF_MUNICIPALITY_NAME: name}
                    return await self.async_step_locality()
                errors["base"] = "no_calendars"

        return self._form(
            step_id,
            CONF_MUNICIPALITY,
            _select(
                [
                    selector.SelectOptionDict(value=slug, label=name)
                    for slug, (name, _) in self._municipalities.items()
                ]
            ),
            errors,
        )

    async def async_step_locality(self, user_input: dict[str, Any] | None = None) -> Any:
        """Choose the locality; some towns list their streets right here."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._data[CONF_LOCALITY] = user_input[CONF_LOCALITY]
            self._place = next(p for p in self._places if p.name == user_input[CONF_LOCALITY])
            if self._place.streets_url is None:
                return await self.async_step_property_type()
            try:
                self._streets = await self._get_client().async_get_places(self._place.streets_url)
            except EkoRegionError:
                errors["base"] = "cannot_connect"
            else:
                if self._streets:
                    return await self.async_step_street()
                errors["base"] = "no_calendars"

        return self._form(
            "locality",
            CONF_LOCALITY,
            _select(_names(self._places)),
            errors,
            {"municipality": self._data[CONF_MUNICIPALITY_NAME]},
        )

    async def async_step_street(self, user_input: dict[str, Any] | None = None) -> Any:
        """Choose the street."""
        if user_input is not None:
            self._data[CONF_STREET] = user_input[CONF_STREET]
            self._place = next(p for p in self._streets if p.name == user_input[CONF_STREET])
            return await self.async_step_property_type()
        return self._form(
            "street",
            CONF_STREET,
            _select(_names(self._streets)),
            None,
            {"locality": self._data[CONF_LOCALITY]},
        )

    async def async_step_property_type(self, user_input: dict[str, Any] | None = None) -> Any:
        """Choose between the residential and the business calendar."""
        kinds = sorted(self._place.documents, reverse=True)
        if not kinds:
            return self.async_abort(reason="no_calendars")  # type: ignore[attr-defined]
        if user_input is None and len(kinds) > 1:
            return self._form(
                "property_type",
                CONF_PROPERTY_TYPE,
                _select(
                    [selector.SelectOptionDict(value=kind, label=kind) for kind in kinds],
                    CONF_PROPERTY_TYPE,
                ),
            )
        kind = user_input[CONF_PROPERTY_TYPE] if user_input else kinds[0]
        self._data[CONF_PROPERTY_TYPE] = kind
        return await self._async_read_calendar(self._place.documents[kind])

    async def _async_read_calendar(self, url: str) -> Any:
        """Make sure the calendar can be read before the location is added."""
        try:
            document = await self._get_client().async_get_document(url)
        except EkoRegionError:
            return self.async_abort(reason="cannot_connect")  # type: ignore[attr-defined]
        assert document is not None  # no cache validators were sent
        try:
            self._schedules = await self.hass.async_add_executor_job(  # type: ignore[attr-defined]
                parse_pdf, document.content
            )
        except ScheduleParseError:
            return self.async_abort(  # type: ignore[attr-defined]
                reason="unreadable", description_placeholders={"url": url}
            )
        return await self.async_step_variant()

    async def async_step_variant(self, user_input: dict[str, Any] | None = None) -> Any:
        """Choose a page when the PDF has calendars for several service levels."""
        pages = [(i, s) for i, s in enumerate(self._schedules) if s is not None]
        if len(pages) == 1:
            self._data[CONF_PAGE] = pages[0][0]
            return await self.async_step_settings()
        if user_input is not None:
            page = int(user_input[CONF_PAGE])
            self._data[CONF_PAGE] = page
            route = next(s.route for i, s in pages if i == page)
            # The route survives a reordered PDF, unless pages share it.
            if route and sum(s.route == route for _, s in pages) == 1:
                self._data[CONF_VARIANT] = route
            return await self.async_step_settings()
        return self._form(
            "variant",
            CONF_PAGE,
            _select(
                [
                    selector.SelectOptionDict(value=str(i), label=_variant_label(i, s))
                    for i, s in pages
                ]
            ),
        )

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> Any:
        """Name the location and finish."""
        data = self._data
        unique_id = "/".join(
            str(part)
            for part in (
                data[CONF_MUNICIPALITY],
                data[CONF_LOCALITY],
                data.get(CONF_STREET, ""),
                data[CONF_PROPERTY_TYPE],
                data.get(CONF_VARIANT, data[CONF_PAGE]),
            )
        )
        if self._is_duplicate(unique_id):
            return self.async_abort(reason="location_exists")  # type: ignore[attr-defined]

        address = ", ".join(p for p in (data[CONF_LOCALITY], data.get(CONF_STREET)) if p)
        if user_input is not None:
            title = (user_input.get(CONF_NAME) or "").strip() or address
            data[CONF_NAME] = title
            data[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            return self._finish(title, unique_id)

        schedule = self._schedules[data[CONF_PAGE]]
        assert schedule is not None
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_NAME,
                        description={"suggested_value": self._defaults.get(CONF_NAME, address)},
                    ): selector.TextSelector(),
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=self._defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1,
                            max=168,
                            step=1,
                            mode=selector.NumberSelectorMode.BOX,
                            unit_of_measurement="h",
                        )
                    ),
                }
            ),
            description_placeholders={
                "address": address,
                "year": str(schedule.year),
                "count": str(len(schedule.pickups)),
            },
        )


class EkoRegionConfigFlow(_LocationSteps, ConfigFlow, domain=DOMAIN):
    """Create the website entry together with the first location."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Locations are subentries of the website entry."""
        return {SUBENTRY_LOCATION: LocationSubentryFlow}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Start with the first location."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return await self._async_municipality_step("user", user_input)

    def _finish(self, title: str, unique_id: str) -> ConfigFlowResult:
        return self.async_create_entry(
            title="Eko-Region",
            data={},
            subentries=[
                ConfigSubentryData(
                    data=self._data,
                    subentry_type=SUBENTRY_LOCATION,
                    title=title,
                    unique_id=unique_id,
                )
            ],
        )


class LocationSubentryFlow(_LocationSteps, ConfigSubentryFlow):
    """Add or reconfigure a location."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Add a location."""
        return await self._async_municipality_step("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change an existing location."""
        return await self._async_municipality_step("reconfigure", user_input)

    @property
    def _is_reconfigure(self) -> bool:
        return self.source == "reconfigure"

    @property
    def _defaults(self) -> dict[str, Any]:
        if not self._is_reconfigure:
            return {}
        data = dict(self._get_reconfigure_subentry().data)
        return {**data, CONF_PAGE: str(data[CONF_PAGE])}

    def _is_duplicate(self, unique_id: str) -> bool:
        own = self._get_reconfigure_subentry().subentry_id if self._is_reconfigure else None
        return any(
            subentry.unique_id == unique_id and subentry.subentry_id != own
            for subentry in self._get_entry().subentries.values()
        )

    def _finish(self, title: str, unique_id: str) -> SubentryFlowResult:
        if self._is_reconfigure:
            return self.async_update_and_abort(
                self._get_entry(),
                self._get_reconfigure_subentry(),
                unique_id=unique_id,
                title=title,
                data=self._data,
            )
        return self.async_create_entry(title=title, data=self._data, unique_id=unique_id)
