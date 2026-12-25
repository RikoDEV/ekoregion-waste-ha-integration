"""End-to-end tests inside Home Assistant.

pip install pytest-homeassistant-custom-component pypdf
python -m pytest tests_ha
"""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.ekoregion_waste.const import DOMAIN
from custom_components.ekoregion_waste.coordinator import LocationData
from custom_components.ekoregion_waste.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.ekoregion_waste.schedule_parser import Pickup
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntryState,
    ConfigSubentryData,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)

LOCATION = {
    "municipality": "makow",
    "municipality_name": "Maków",
    "locality": "Sielce Lewe",
    "property_type": "residential",
    "page": 0,
    "name": "Dom",
    "scan_interval": 12,
}


@pytest.fixture(autouse=True)
async def _clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/Warsaw")
    freezer.move_to("2027-05-03 10:00:00+02:00")


async def add_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Eko-Region",
        subentries_data=[
            ConfigSubentryData(
                data=LOCATION,
                subentry_type="location",
                title="Dom",
                unique_id="makow/Sielce Lewe//residential/0",
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def only_coordinator(entry: MockConfigEntry):
    return next(iter(entry.runtime_data.coordinators.values()))


async def test_config_flow_locality(hass: HomeAssistant, site) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "user"
    configure = hass.config_entries.flow.async_configure
    result = await configure(result["flow_id"], {"municipality": "makow"})
    assert result["step_id"] == "locality"
    result = await configure(result["flow_id"], {"locality": "Sielce Lewe"})
    # one property type and one page: straight to the settings
    assert result["step_id"] == "settings"
    assert result["description_placeholders"]["year"] == "2027"
    result = await configure(result["flow_id"], {"name": "Dom", "scan_interval": 6})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is ConfigEntryState.LOADED
    (subentry,) = entry.subentries.values()
    assert subentry.title == "Dom"
    assert subentry.data["scan_interval"] == 6
    assert hass.states.get("calendar.dom_waste_collection") is not None

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["reason"] in ("already_configured", "single_instance_allowed")


async def test_config_flow_offline(hass: HomeAssistant, site) -> None:
    site.online = False
    site.publish()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["reason"] == "cannot_connect"


async def test_add_street_with_several_calendars(hass: HomeAssistant, site) -> None:
    entry = await add_entry(hass)
    site.pdf = "belchatow_miasto_53a_b_c_e_9x.pdf"
    site.publish()
    flow = hass.config_entries.subentries
    result = await flow.async_init((entry.entry_id, "location"), context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"municipality": "makow"})
    result = await flow.async_configure(result["flow_id"], {"locality": "Maków"})
    assert result["step_id"] == "street"
    result = await flow.async_configure(result["flow_id"], {"street": "ul. Akacjowa"})
    assert result["step_id"] == "variant"
    result = await flow.async_configure(result["flow_id"], {"page": "1"})
    result = await flow.async_configure(result["flow_id"], {"scan_interval": 12})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Maków, ul. Akacjowa"
    assert result["data"]["variant"] == "53b"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(entry.runtime_data.coordinators) == 2


async def test_duplicate_and_reconfigure(hass: HomeAssistant, site) -> None:
    entry = await add_entry(hass)
    flow = hass.config_entries.subentries
    result = await flow.async_init((entry.entry_id, "location"), context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"municipality": "makow"})
    result = await flow.async_configure(result["flow_id"], {"locality": "Sielce Lewe"})
    assert result["reason"] == "location_exists"

    (subentry_id,) = entry.subentries
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    assert result["step_id"] == "reconfigure"
    result = await flow.async_configure(result["flow_id"], {"municipality": "makow"})
    result = await flow.async_configure(result["flow_id"], {"locality": "Sielce Prawe"})
    result = await flow.async_configure(result["flow_id"], {"name": "Dom", "scan_interval": 24})
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.subentries[subentry_id].data["locality"] == "Sielce Prawe"
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1


async def test_entities(hass: HomeAssistant, site, freezer) -> None:
    freezer.move_to("2027-05-03 20:00:00+02:00")  # no regular check before midnight
    await add_entry(hass)
    # Monday 3 May 2027; bio is collected on 4(wt)
    state = hass.states.get("calendar.dom_waste_collection")
    assert state.state == "off"
    assert state.attributes["message"] == "Bio"
    assert state.attributes["start_time"] == "2027-05-04 00:00:00"
    assert hass.states.get("sensor.dom_next_pickup").state == "2027-05-04"
    assert hass.states.get("sensor.dom_next_pickup").attributes["waste_types"] == ["bio"]
    assert hass.states.get("sensor.dom_next_pickup_waste").state == "Bio"
    assert hass.states.get("sensor.dom_days_to_pickup").state == "1"
    assert hass.states.get("sensor.dom_paper").state == "2027-07-19"
    assert hass.states.get("sensor.dom_bio").attributes["moved"] is True
    assert hass.states.get("sensor.dom_schedule_valid_until").state == "2027-12-31"
    assert hass.states.get("binary_sensor.dom_pickup_today").state == "off"
    tomorrow = hass.states.get("binary_sensor.dom_pickup_tomorrow")
    assert tomorrow.state == "on"
    assert tomorrow.attributes["waste_names"] == ["Bio"]
    assert hass.states.get("sensor.dom_ash") is None

    # everything moves on at midnight, without a download
    calls = site.mocker.call_count
    freezer.move_to("2027-05-04 00:00:00+02:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.dom_pickup_today").state == "on"
    assert hass.states.get("binary_sensor.dom_pickup_tomorrow").state == "off"
    assert hass.states.get("sensor.dom_days_to_pickup").state == "0"
    assert site.mocker.call_count == calls

    result = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": "calendar.dom_waste_collection",
            "start_date_time": "2027-05-01 00:00:00",
            "end_date_time": "2027-06-01 00:00:00",
        },
        blocking=True,
        return_response=True,
    )
    events = result["calendar.dom_waste_collection"]["events"]
    assert [(e["start"], e["summary"]) for e in events] == [
        ("2027-05-04", "Bio"),
        ("2027-05-10", "Metals and plastics"),
        ("2027-05-13", "Mixed waste"),
        ("2027-05-17", "Bio"),
        ("2027-05-28", "Mixed waste"),
        ("2027-05-31", "Bio"),
    ]


async def test_polish_names(hass: HomeAssistant, site) -> None:
    hass.config.language = "pl"
    entry = await add_entry(hass)
    assert entry.runtime_data.waste_names["glass"] == "Szkło"


async def test_keeps_calendar_when_offline(hass: HomeAssistant, site, freezer) -> None:
    entry = await add_entry(hass)
    site.online = False
    site.publish()
    await tick(hass, freezer, timedelta(hours=12, minutes=1))
    assert not only_coordinator(entry).last_update_success
    assert hass.states.get("sensor.dom_next_pickup").state == "2027-05-04"

    # also after a restart
    await tick(hass, freezer, timedelta(seconds=5))  # delayed save
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.dom_next_pickup").state == "2027-05-04"

    # and the site is asked again soon
    site.online = True
    site.publish()
    await tick(hass, freezer, timedelta(minutes=31))
    assert only_coordinator(entry).last_update_success


async def test_starts_offline_then_recovers(hass: HomeAssistant, site, freezer) -> None:
    site.online = False
    site.publish()
    entry = await add_entry(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("calendar.dom_waste_collection").state == "unavailable"
    assert hass.states.get("sensor.dom_bio") is None
    site.online = True
    site.publish()
    await tick(hass, freezer, timedelta(minutes=31))
    assert hass.states.get("calendar.dom_waste_collection").state == "off"
    assert hass.states.get("sensor.dom_bio").state == "2027-05-04"


async def test_unchanged_document(hass: HomeAssistant, site, freezer) -> None:
    await add_entry(hass)
    site.modified = False
    site.publish()
    before = hass.states.get("sensor.dom_last_check").state
    await tick(hass, freezer, timedelta(hours=12, minutes=1))
    headers = site.mocker.mock_calls[-1][3]
    assert headers["If-None-Match"] == '"makow_36.pdf"'
    assert hass.states.get("sensor.dom_last_check").state != before
    assert hass.states.get("event.dom_schedule_change").state == "unknown"


async def test_changed_document(hass: HomeAssistant, site, freezer) -> None:
    entry = await add_entry(hass)
    site.pdf = "kleszczow_1.pdf"
    site.publish()
    await tick(hass, freezer, timedelta(hours=12, minutes=1))
    event = hass.states.get("event.dom_schedule_change")
    assert event.attributes["event_type"] == "updated"
    assert event.attributes["year"] == 2027
    assert "2027-01-05 ash" in event.attributes["added"]
    assert hass.states.get("sensor.dom_ash") is not None  # a new waste type
    assert set(only_coordinator(entry).data.years) == {2027}


async def test_new_year_keeps_the_current_one(hass: HomeAssistant, site, freezer) -> None:
    freezer.move_to("2026-11-20 10:00:00+01:00")
    site.pdf = "belchatow_miasto_53a_b_c_e_9x.pdf"  # 2026
    site.publish()
    entry = await add_entry(hass)
    assert hass.states.get("sensor.dom_schedule_valid_until").state == "2026-12-31"
    december = hass.states.get("sensor.dom_mixed_waste").state
    assert december.startswith("2026-12")

    site.pdf = "makow_36.pdf"  # 2027 under the same address
    site.publish()
    await tick(hass, freezer, timedelta(hours=12, minutes=1))
    data = only_coordinator(entry).data
    assert set(data.years) == {2026, 2027}
    assert hass.states.get("sensor.dom_mixed_waste").state == december
    assert hass.states.get("sensor.dom_schedule_valid_until").state == "2027-12-31"
    event = hass.states.get("event.dom_schedule_change")
    assert event.attributes["event_type"] == "new_year"


async def test_repair_issues(hass: HomeAssistant, site, freezer) -> None:
    entry = await add_entry(hass)
    (key,) = entry.subentries
    issues = ir.async_get(hass)

    original = site.locality_html
    site.locality_html = original.replace("Sielce Lewe", "Sielce")
    site.publish()
    await tick(hass, freezer, timedelta(hours=12, minutes=1))
    assert issues.async_get_issue(DOMAIN, f"location_not_found_{key}")
    assert hass.states.get("sensor.dom_next_pickup").state == "2027-05-04"

    site.locality_html = original
    site.pdf = "harmonogram.html"  # not a PDF
    site.publish()
    await tick(hass, freezer, timedelta(minutes=31))
    assert not issues.async_get_issue(DOMAIN, f"location_not_found_{key}")
    assert issues.async_get_issue(DOMAIN, f"calendar_unreadable_{key}")

    site.pdf = "makow_36.pdf"
    site.publish()
    await tick(hass, freezer, timedelta(minutes=31))
    assert not issues.async_get_issue(DOMAIN, f"calendar_unreadable_{key}")

    freezer.move_to("2028-01-02 10:00:00+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert issues.async_get_issue(DOMAIN, f"calendar_expired_{key}")
    assert hass.states.get("sensor.dom_next_pickup").state == "unknown"


async def test_refresh_button(hass: HomeAssistant, site) -> None:
    await add_entry(hass)
    calls = site.mocker.call_count
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.dom_check_for_changes"}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert site.mocker.call_count > calls


async def test_delete_device_and_entry(hass: HomeAssistant, site, hass_storage) -> None:
    entry = await add_entry(hass)
    registry = dr.async_get(hass)
    (device,) = dr.async_entries_for_config_entry(registry, entry.entry_id)
    from custom_components.ekoregion_waste import async_remove_config_entry_device

    assert await async_remove_config_entry_device(hass, entry, device)
    registry.async_remove_device(device.id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not entry.subentries
    assert not dr.async_entries_for_config_entry(registry, entry.entry_id)
    assert not er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert await hass.config_entries.async_remove(entry.entry_id)
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


async def test_diagnostics_hide_the_address(hass: HomeAssistant, site) -> None:
    entry = await add_entry(hass)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert "Sielce" not in str(result["locations"][0]["settings"])
    assert result["locations"][0]["data"]["years"]["2027"]


async def test_bulky_period_does_not_hide_pickups() -> None:
    from datetime import date

    data = LocationData(
        years={
            2027: [
                Pickup(date(2027, 5, 6), "bulky", date(2027, 5, 14)),
                Pickup(date(2027, 5, 10), "paper", date(2027, 5, 10)),
            ]
        }
    )
    assert [p.waste for p in data.next_pickups(date(2027, 5, 7))] == ["paper"]
    assert data.next_of("bulky", date(2027, 5, 14)) is not None
    assert data.next_of("bulky", date(2027, 5, 15)) is None
    assert data.on_day(date(2027, 5, 6)) == []
    assert LocationData.from_dict(data.as_dict()) == data
