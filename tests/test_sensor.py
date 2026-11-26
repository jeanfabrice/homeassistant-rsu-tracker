"""Tests for the sensors and their updates."""

from __future__ import annotations

from datetime import datetime

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.rsu_tracker.const import DOMAIN

from .conftest import ENTRY_DATA, PRICE_ENTITY, USD, grants_of

UNVESTED_VALUE = "sensor.rsu_tracker_unvested_value"
NEXT_VALUE = "sensor.rsu_tracker_next_vesting_value"
UNVESTED_UNITS = "sensor.rsu_tracker_unvested_rsus"
NEXT_UNITS = "sensor.rsu_tracker_rsus_at_next_vesting"
NEXT_DATE = "sensor.rsu_tracker_next_vesting_date"


def _local(*args: int) -> datetime:
    return dt_util.as_utc(datetime(*args, tzinfo=dt_util.get_default_time_zone()))


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
async def setup_reference(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> MockConfigEntry:
    """Set up the entry on the reference date at a price of 80.00."""
    await hass.config.async_set_time_zone("Europe/Paris")
    freezer.move_to(_local(2026, 11, 24, 12, 0, 0))
    hass.states.async_set(PRICE_ENTITY, "80.00", USD)
    await _setup(hass, mock_entry)
    return mock_entry


async def test_reference_states(
    hass: HomeAssistant, setup_reference: MockConfigEntry
) -> None:
    """The fictional grants give the expected figures."""
    assert hass.states.get(UNVESTED_UNITS).state == "929"
    assert hass.states.get(NEXT_UNITS).state == "108"
    assert hass.states.get(NEXT_DATE).state == "2026-12-08"

    unvested = hass.states.get(UNVESTED_VALUE)
    assert unvested.state == "74320"
    assert unvested.attributes["unit_of_measurement"] == "USD"
    assert unvested.attributes["device_class"] == "monetary"
    assert unvested.attributes["state_class"] == "total"
    assert unvested.attributes["price"] == 80
    assert unvested.attributes["price_entity"] == PRICE_ENTITY
    assert unvested.attributes["rsu"] == 929

    next_value = hass.states.get(NEXT_VALUE)
    assert next_value.state == "8640"
    assert next_value.attributes["next_vesting_date"] == "2026-12-08"
    assert next_value.attributes["rsu"] == 108

    units = hass.states.get(UNVESTED_UNITS)
    assert units.attributes["unit_of_measurement"] == "RSU"
    assert units.attributes["state_class"] == "measurement"


async def test_device_and_unique_ids(
    hass: HomeAssistant,
    setup_reference: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """All sensors belong to one service device."""
    devices = dr.async_entries_for_config_entry(
        device_registry, setup_reference.entry_id
    )
    assert len(devices) == 1
    device = devices[0]
    assert (DOMAIN, setup_reference.entry_id) in device.identifiers
    assert device.entry_type is dr.DeviceEntryType.SERVICE
    entities = er.async_entries_for_config_entry(
        entity_registry, setup_reference.entry_id
    )
    assert len(entities) == 5
    assert all(e.device_id == device.id for e in entities)
    assert {e.unique_id for e in entities} == {
        f"{setup_reference.entry_id}_{key}"
        for key in (
            "unvested_value",
            "next_vesting_value",
            "unvested_units",
            "next_vesting_units",
            "next_vesting_date",
        )
    }


@pytest.mark.parametrize("price", ["unknown", "unavailable", "0", "-3", "not a number"])
async def test_bad_price_makes_values_unavailable(
    hass: HomeAssistant, setup_reference: MockConfigEntry, price: str
) -> None:
    """Value sensors are unavailable, never 0, without a usable price."""
    hass.states.async_set(PRICE_ENTITY, price)
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_VALUE).state == STATE_UNAVAILABLE
    assert hass.states.get(NEXT_VALUE).state == STATE_UNAVAILABLE
    assert hass.states.get(UNVESTED_UNITS).state == "929"
    assert hass.states.get(NEXT_UNITS).state == "108"


async def test_price_change_updates_values(
    hass: HomeAssistant, setup_reference: MockConfigEntry
) -> None:
    """A new price is applied immediately."""
    hass.states.async_set(PRICE_ENTITY, "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set(PRICE_ENTITY, "100.5", USD)
    await hass.async_block_till_done()
    # The state is exact; only the display is rounded.
    assert hass.states.get(UNVESTED_VALUE).state == "93364.5"
    assert hass.states.get(NEXT_VALUE).state == "10854"
    assert hass.states.get(UNVESTED_VALUE).attributes["price"] == 100.5


async def test_missing_price_entity_at_startup(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The price sensor may appear after the integration."""
    freezer.move_to(_local(2026, 11, 24, 12, 0, 0))
    await _setup(hass, mock_entry)
    assert hass.states.get(UNVESTED_VALUE).state == STATE_UNAVAILABLE
    assert hass.states.get(UNVESTED_UNITS).state == "929"
    hass.states.async_set(PRICE_ENTITY, "80")
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_VALUE).state == "74320"


async def test_midnight_recompute(
    hass: HomeAssistant,
    setup_reference: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Elapsed periods advance just after local midnight on the vesting day."""
    freezer.move_to(_local(2026, 12, 7, 0, 0, 5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_UNITS).state == "929"

    freezer.move_to(_local(2026, 12, 8, 0, 0, 5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_UNITS).state == "821"
    assert hass.states.get(NEXT_DATE).state == "2027-03-08"
    assert hass.states.get(UNVESTED_VALUE).state == str(821 * 80)


async def test_no_active_grant(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Without active grants the next vesting is unknown."""
    freezer.move_to(_local(2026, 11, 24, 12, 0, 0))
    hass.states.async_set(PRICE_ENTITY, "80")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        minor_version=5,
        data=dict(ENTRY_DATA),
    )
    await _setup(hass, entry)
    assert hass.states.get(UNVESTED_UNITS).state == "0"
    assert hass.states.get(UNVESTED_VALUE).state == "0"
    assert hass.states.get(NEXT_DATE).state == STATE_UNKNOWN
    assert hass.states.get(NEXT_UNITS).state == STATE_UNKNOWN
    assert hass.states.get(NEXT_VALUE).state == STATE_UNKNOWN


async def test_unload(hass: HomeAssistant, setup_reference: MockConfigEntry) -> None:
    """The entry unloads cleanly and stops tracking the price."""
    assert await hass.config_entries.async_unload(setup_reference.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set(PRICE_ENTITY, "90")
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_VALUE).state == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("state_unit", "registry_unit", "ha_currency", "expected"),
    [
        ("USD", None, "EUR", "USD"),
        ("usd", None, "EUR", "USD"),
        (None, "CHF", "EUR", "CHF"),
        ("$", None, "EUR", "EUR"),
        (None, None, "GBP", "GBP"),
    ],
    ids=["state", "lowercase", "registry", "non-iso-unit", "ha-config"],
)
async def test_currency_detection(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    state_unit,
    registry_unit,
    ha_currency,
    expected,
) -> None:
    """The currency comes from the price sensor, then from Home Assistant."""
    await hass.config.async_update(currency=ha_currency)
    if registry_unit:
        entity_registry.async_get_or_create(
            "sensor",
            "test",
            "price",
            suggested_object_id="fictional_share_price",
            unit_of_measurement=registry_unit,
        )
    attrs = {"unit_of_measurement": state_unit} if state_unit else {}
    hass.states.async_set(PRICE_ENTITY, "80", attrs)
    await _setup(hass, mock_entry)
    for entity_id in (UNVESTED_VALUE, NEXT_VALUE):
        assert hass.states.get(entity_id).attributes["unit_of_measurement"] == expected


async def test_forced_currency(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A currency forced in the settings wins over the sensor unit."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        minor_version=5,
        data={**ENTRY_DATA, "currency": "JPY"},
    )
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, entry)
    assert hass.states.get(UNVESTED_VALUE).attributes["unit_of_measurement"] == "JPY"


async def test_migrate_drops_setup_currency(hass: HomeAssistant) -> None:
    """Entries created when the currency was asked at setup are migrated."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        version=1,
        minor_version=1,
        data={**ENTRY_DATA, "currency": "USD", "precision": 2},
        options={"grants": []},
    )
    hass.states.async_set(PRICE_ENTITY, "80", {"unit_of_measurement": "CAD"})
    await _setup(hass, entry)
    assert entry.minor_version == 5
    assert "currency" not in entry.data
    assert "precision" not in entry.data
    assert hass.states.get(UNVESTED_VALUE).attributes["unit_of_measurement"] == "CAD"


async def test_migrate_drops_precision(hass: HomeAssistant) -> None:
    """The removed "value decimals" setting is dropped, grants are kept."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        version=1,
        minor_version=2,
        data={**ENTRY_DATA, "precision": 0},
        options={
            "grants": [{"date": "2026-06-08", "total": 480}],
            "settings": {**ENTRY_DATA, "precision": 2, "currency": "EUR"},
        },
    )
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, entry)
    assert entry.minor_version == 5
    assert "precision" not in entry.data
    assert "settings" not in entry.options
    assert entry.data["currency"] == "EUR"
    assert grants_of(entry) == [{"date": "2026-06-08", "total": 480}]


async def test_display_precision_suggested(
    hass: HomeAssistant,
    setup_reference: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Value sensors suggest a display precision of 0 to Home Assistant."""
    for entity_id in (UNVESTED_VALUE, NEXT_VALUE):
        options = entity_registry.async_get(entity_id).options
        assert options["sensor"]["suggested_display_precision"] == 0


async def test_migrate_grants_to_subentries(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Grants stored in the options become subentries, figures unchanged."""
    freezer.move_to(_local(2026, 11, 24, 12, 0, 0))
    legacy = [
        {"date": "2022-12-08", "total": 400},
        {"date": "2023-12-08", "total": 350},
        {"date": "2025-06-08", "total": 500},
        {"date": "2026-06-08", "total": 480},
        {"date": "2027-01-15", "total": 300},
    ]
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        version=1,
        minor_version=3,
        data=dict(ENTRY_DATA),
        options={"grants": legacy},
    )
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, entry)
    assert entry.minor_version == 5
    assert "grants" not in entry.options
    assert grants_of(entry) == legacy
    titles = sorted(sub.title for sub in entry.subentries.values())
    assert titles[0] == "2022-12-08 — 400 RSU"
    assert hass.states.get(UNVESTED_UNITS).state == "929"
    assert hass.states.get(UNVESTED_VALUE).state == "74320"


async def test_migrate_settings_to_data(hass: HomeAssistant) -> None:
    """Settings overrides in the options move into the entry data."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        version=1,
        minor_version=4,
        data=dict(ENTRY_DATA),
        options={"settings": {**ENTRY_DATA, "periods": 12, "currency": None}},
    )
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, entry)
    assert entry.minor_version == 5
    assert entry.options == {}
    assert entry.data["periods"] == 12
    assert "currency" not in entry.data


# --------------------------------------------------------------------------
# Currency conversion
# --------------------------------------------------------------------------

RATE_ENTITY = "sensor.usd_eur"


def _converting_entry(invert: bool = False, target: str = "EUR") -> MockConfigEntry:
    from .conftest import FICTIONAL_GRANTS, grant_subentry

    return MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        minor_version=5,
        data={
            **ENTRY_DATA,
            "target_currency": target,
            "rate_entity": RATE_ENTITY,
            "rate_invert": invert,
        },
        subentries_data=[grant_subentry(g) for g in FICTIONAL_GRANTS],
    )


@pytest.fixture
def frozen_reference(freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    """Freeze time on the reference date."""
    freezer.move_to(_local(2026, 11, 24, 12, 0, 0))
    return freezer


@pytest.mark.parametrize(
    ("rate", "invert", "unvested", "next_value", "applied"),
    [
        ("0.9", False, "66888", "7776", 0.9),
        ("1.25", True, "59456", "6912", 0.8),
    ],
    ids=["direct", "inverted"],
)
async def test_conversion(
    hass: HomeAssistant,
    frozen_reference,
    rate,
    invert,
    unvested,
    next_value,
    applied,
) -> None:
    """Values are converted with the rate sensor, price stays in USD."""
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    hass.states.async_set(RATE_ENTITY, rate)
    await _setup(hass, _converting_entry(invert))
    state = hass.states.get(UNVESTED_VALUE)
    assert state.state == unvested
    assert state.attributes["unit_of_measurement"] == "EUR"
    assert state.attributes["price"] == 80
    assert state.attributes["source_currency"] == "USD"
    assert state.attributes["exchange_rate"] == applied
    assert state.attributes["exchange_rate_entity"] == RATE_ENTITY
    assert state.attributes["exchange_rate_updated"] is not None
    assert hass.states.get(NEXT_VALUE).state == next_value
    # Counts are not affected.
    assert hass.states.get(UNVESTED_UNITS).state == "929"


async def test_conversion_follows_rate_changes(
    hass: HomeAssistant, frozen_reference
) -> None:
    """A new rate is applied immediately."""
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    hass.states.async_set(RATE_ENTITY, "0.9")
    await _setup(hass, _converting_entry())
    hass.states.async_set(RATE_ENTITY, "0.5")
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_VALUE).state == "37160"


async def test_conversion_keeps_last_rate(
    hass: HomeAssistant, frozen_reference
) -> None:
    """An unavailable rate sensor keeps the last known rate."""
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    hass.states.async_set(RATE_ENTITY, "0.9")
    await _setup(hass, _converting_entry())
    hass.states.async_set(RATE_ENTITY, "unavailable")
    await hass.async_block_till_done()
    state = hass.states.get(UNVESTED_VALUE)
    assert state.state == "66888"
    assert state.attributes["exchange_rate"] == 0.9


async def test_conversion_last_rate_survives_restart(
    hass: HomeAssistant, hass_storage, frozen_reference
) -> None:
    """The last known rate is restored from storage after a restart."""
    entry = _converting_entry()
    hass_storage[f"rsu_tracker.{entry.entry_id}.rate"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"rsu_tracker.{entry.entry_id}.rate",
        "data": {
            "source": "USD",
            "target": "EUR",
            "entity": RATE_ENTITY,
            "invert": False,
            "rate": "0.9",
            "updated": "2026-11-23T17:00:00+00:00",
        },
    }
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    hass.states.async_set(RATE_ENTITY, "unavailable")
    await _setup(hass, entry)
    state = hass.states.get(UNVESTED_VALUE)
    assert state.state == "66888"
    assert state.attributes["exchange_rate_updated"] == "2026-11-23T17:00:00+00:00"


async def test_conversion_ignores_rate_of_other_settings(
    hass: HomeAssistant, hass_storage, frozen_reference
) -> None:
    """A stored rate for another direction or currency is not reused."""
    entry = _converting_entry(invert=True)
    hass_storage[f"rsu_tracker.{entry.entry_id}.rate"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"rsu_tracker.{entry.entry_id}.rate",
        "data": {
            "source": "USD",
            "target": "EUR",
            "entity": RATE_ENTITY,
            "invert": False,
            "rate": "0.9",
            "updated": None,
        },
    }
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, entry)
    assert hass.states.get(UNVESTED_VALUE).state == STATE_UNAVAILABLE


async def test_conversion_without_any_rate(
    hass: HomeAssistant, frozen_reference
) -> None:
    """Without any rate ever read, converted values are unavailable."""
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    hass.states.async_set(RATE_ENTITY, "unknown")
    await _setup(hass, _converting_entry())
    assert hass.states.get(UNVESTED_VALUE).state == STATE_UNAVAILABLE
    assert hass.states.get(NEXT_VALUE).state == STATE_UNAVAILABLE
    assert hass.states.get(UNVESTED_UNITS).state == "929"


async def test_conversion_to_same_currency(
    hass: HomeAssistant, frozen_reference
) -> None:
    """Converting to the price currency needs no rate."""
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, _converting_entry(target="USD"))
    state = hass.states.get(UNVESTED_VALUE)
    assert state.state == "74320"
    assert state.attributes["unit_of_measurement"] == "USD"
    assert "exchange_rate" not in state.attributes


async def test_remove_entry_deletes_stored_rate(
    hass: HomeAssistant, hass_storage, frozen_reference
) -> None:
    """Removing the entry deletes its stored exchange rate."""
    entry = _converting_entry()
    key = f"rsu_tracker.{entry.entry_id}.rate"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {}}
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    hass.states.async_set(RATE_ENTITY, "0.9")
    await _setup(hass, entry)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


# --------------------------------------------------------------------------
# Repair issue: price currency guessed
# --------------------------------------------------------------------------


def _issue(issue_registry: ir.IssueRegistry, entry: MockConfigEntry):
    return issue_registry.async_get_issue(
        DOMAIN, f"price_currency_unknown_{entry.entry_id}"
    )


@pytest.mark.parametrize(
    "attrs", [{"unit_of_measurement": "$"}, {}], ids=["symbol", "none"]
)
async def test_currency_issue_raised(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    issue_registry: ir.IssueRegistry,
    attrs,
) -> None:
    """A price unit that is not a currency code raises a repair issue."""
    await hass.config.async_update(currency="EUR")
    hass.states.async_set(PRICE_ENTITY, "80", attrs)
    await _setup(hass, mock_entry)
    issue = _issue(issue_registry, mock_entry)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_key == "price_currency_unknown"
    assert issue.translation_placeholders["currency"] == "EUR"
    assert issue.translation_placeholders["unit"] == attrs.get(
        "unit_of_measurement", "—"
    )
    assert issue.translation_placeholders["price_entity"] == PRICE_ENTITY


async def test_currency_issue_not_raised_with_code(
    hass: HomeAssistant, mock_entry: MockConfigEntry, issue_registry
) -> None:
    """A currency code as unit raises no issue."""
    hass.states.async_set(PRICE_ENTITY, "80", USD)
    await _setup(hass, mock_entry)
    assert _issue(issue_registry, mock_entry) is None


async def test_currency_issue_not_raised_while_unavailable(
    hass: HomeAssistant, mock_entry: MockConfigEntry, issue_registry
) -> None:
    """An unavailable price sensor (no unit yet) raises no issue."""
    hass.states.async_set(PRICE_ENTITY, "unavailable")
    await _setup(hass, mock_entry)
    assert _issue(issue_registry, mock_entry) is None


async def test_currency_issue_not_raised_when_forced(
    hass: HomeAssistant, issue_registry
) -> None:
    """A forced currency makes the sensor unit irrelevant."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        minor_version=5,
        data={**ENTRY_DATA, "currency": "USD"},
    )
    hass.states.async_set(PRICE_ENTITY, "80", {"unit_of_measurement": "$"})
    await _setup(hass, entry)
    assert _issue(issue_registry, entry) is None


async def test_currency_issue_cleared(
    hass: HomeAssistant, mock_entry: MockConfigEntry, issue_registry
) -> None:
    """The issue disappears when the unit becomes a code, or on removal."""
    hass.states.async_set(PRICE_ENTITY, "80", {"unit_of_measurement": "$"})
    await _setup(hass, mock_entry)
    assert _issue(issue_registry, mock_entry) is not None
    hass.states.async_set(PRICE_ENTITY, "81", USD)
    await hass.async_block_till_done()
    assert _issue(issue_registry, mock_entry) is None

    hass.states.async_set(PRICE_ENTITY, "82", {"unit_of_measurement": "$"})
    await hass.async_block_till_done()
    assert _issue(issue_registry, mock_entry) is not None
    await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(issue_registry, mock_entry) is None
