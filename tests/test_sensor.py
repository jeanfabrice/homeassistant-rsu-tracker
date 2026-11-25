"""Tests for the sensors and their updates."""

from __future__ import annotations

from datetime import datetime

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.rsu_tracker.const import CONF_GRANTS, DOMAIN

from .conftest import ENTRY_DATA, PRICE_ENTITY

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
    hass.states.async_set(PRICE_ENTITY, "80.00")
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
    hass.states.async_set(PRICE_ENTITY, "100.5")
    await hass.async_block_till_done()
    assert hass.states.get(UNVESTED_VALUE).state == "93365"  # 929 * 100.5 = 93364.5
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
        data=dict(ENTRY_DATA),
        options={CONF_GRANTS: []},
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
