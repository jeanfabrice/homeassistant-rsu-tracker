"""Tests for the config flow, grant subentry flows and options flow."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rsu_tracker.const import CONF_SETTINGS, DOMAIN

from .conftest import ENTRY_DATA, PRICE_ENTITY, grants_of

UNVESTED_UNITS = "sensor.rsu_tracker_unvested_rsus"

SETTINGS_INPUT = {
    "price_entity": PRICE_ENTITY,
    "periods": 16,
    "interval_months": 3,
    "schedule": "calendar",
    "vesting_day": 8,
    "first_month": 3,
}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    hass.states.async_set(PRICE_ENTITY, "80")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _subentry_id(entry: MockConfigEntry, date: str, total: int) -> str:
    for sub in entry.subentries.values():
        if sub.data == {"date": date, "total": total}:
            return sub.subentry_id
    raise AssertionError("grant not found")


async def _start_add(hass: HomeAssistant, entry: MockConfigEntry):
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "grant"), context={"source": config_entries.SOURCE_USER}
    )


async def _start_edit(hass: HomeAssistant, entry: MockConfigEntry, subentry_id: str):
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "grant"),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": subentry_id,
        },
    )


# --------------------------------------------------------------------------
# Config flow
# --------------------------------------------------------------------------


async def test_user_flow(hass: HomeAssistant) -> None:
    """The two setup steps create an entry with the defaults and no grant."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "My RSUs", "price_entity": PRICE_ENTITY}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "plan"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "periods": 16.0,
            "interval_months": 3.0,
            "schedule": "calendar",
            "vesting_day": 8.0,
            "first_month": 3.0,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "My RSUs"
    assert result["data"] == ENTRY_DATA
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.minor_version == 4
    assert entry.subentries == {}
    assert len(hass.states.async_entity_ids("sensor")) == 5


# --------------------------------------------------------------------------
# Grant subentries
# --------------------------------------------------------------------------


async def test_add_grant(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Adding a grant creates a subentry and updates the sensors."""
    await _setup(hass, mock_entry)
    result = await _start_add(hass, mock_entry)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"date": "2024-03-08", "total": 160.0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "2024-03-08 — 160 RSU"
    await hass.async_block_till_done()
    assert {"date": "2024-03-08", "total": 160} in grants_of(mock_entry)
    assert len(grants_of(mock_entry)) == 6
    assert hass.states.get(UNVESTED_UNITS) is not None


@pytest.mark.parametrize(
    ("user_input", "error"),
    [
        ({"date": "2022-12-08", "total": 400}, "duplicate_grant"),
        ({"date": "2024-03-08", "total": 1.5}, "invalid_total"),
    ],
)
async def test_add_grant_errors(
    hass: HomeAssistant, mock_entry: MockConfigEntry, user_input, error
) -> None:
    """Invalid or duplicate grants are rejected."""
    await _setup(hass, mock_entry)
    result = await _start_add(hass, mock_entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert len(grants_of(mock_entry)) == 5


@pytest.mark.parametrize(
    "user_input",
    [{"date": "2024-03-08", "total": 0}, {"date": "2024-02-30", "total": 10}],
)
async def test_add_grant_rejected_by_selectors(
    hass: HomeAssistant, mock_entry: MockConfigEntry, user_input
) -> None:
    """The form selectors already reject a zero total or an impossible date."""
    await _setup(hass, mock_entry)
    result = await _start_add(hass, mock_entry)
    with pytest.raises(InvalidData):
        await hass.config_entries.subentries.async_configure(
            result["flow_id"], user_input
        )


async def test_add_grant_entry_not_loaded(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Grants cannot be added while the entry is not loaded."""
    mock_entry.add_to_hass(hass)
    result = await _start_add(hass, mock_entry)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_loaded"


async def test_edit_grant(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """A grant can be edited in place."""
    await _setup(hass, mock_entry)
    subentry_id = _subentry_id(mock_entry, "2026-06-08", 480)
    result = await _start_edit(hass, mock_entry, subentry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["description_placeholders"] == {"grant": "2026-06-08 — 480 RSU"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"date": "2026-06-08", "total": 640}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    subentry = mock_entry.subentries[subentry_id]
    assert dict(subentry.data) == {"date": "2026-06-08", "total": 640}
    assert subentry.title == "2026-06-08 — 640 RSU"
    assert subentry.unique_id == "2026-06-08|640"
    assert len(grants_of(mock_entry)) == 5


async def test_edit_grant_unchanged(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Saving a grant without changes is not a duplicate of itself."""
    await _setup(hass, mock_entry)
    subentry_id = _subentry_id(mock_entry, "2026-06-08", 480)
    result = await _start_edit(hass, mock_entry, subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"date": "2026-06-08", "total": 480}
    )
    assert result["type"] is FlowResultType.ABORT


async def test_edit_grant_duplicate(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Editing a grant into another existing grant is rejected."""
    await _setup(hass, mock_entry)
    subentry_id = _subentry_id(mock_entry, "2026-06-08", 480)
    result = await _start_edit(hass, mock_entry, subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"date": "2022-12-08", "total": 400}
    )
    assert result["errors"] == {"base": "duplicate_grant"}


async def test_delete_grant(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Deleting a subentry (UI delete button) removes the grant."""
    await _setup(hass, mock_entry)
    subentry_id = _subentry_id(mock_entry, "2022-12-08", 400)
    assert hass.config_entries.async_remove_subentry(mock_entry, subentry_id)
    await hass.async_block_till_done()
    assert len(grants_of(mock_entry)) == 4
    # Grant A (25 unvested RSUs) is gone: 929 - 25.
    assert hass.states.get(UNVESTED_UNITS).state == "904"


# --------------------------------------------------------------------------
# Options flow: settings
# --------------------------------------------------------------------------


async def test_settings(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Settings override the setup data and keep the grants."""
    await _setup(hass, mock_entry)
    hass.states.async_set("sensor.other_price", "50")
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **SETTINGS_INPUT,
            "price_entity": "sensor.other_price",
            "currency": "EUR",
            "schedule": "grant",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert mock_entry.options[CONF_SETTINGS]["currency"] == "EUR"
    assert mock_entry.options[CONF_SETTINGS]["schedule"] == "grant"
    assert len(grants_of(mock_entry)) == 5
    state = hass.states.get("sensor.rsu_tracker_unvested_value")
    assert state.attributes["unit_of_measurement"] == "EUR"
    assert state.attributes["price_entity"] == "sensor.other_price"


async def test_settings_invalid_currency(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The settings step validates the currency."""
    await _setup(hass, mock_entry)
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**SETTINGS_INPUT, "currency": "dollars"}
    )
    assert result["errors"] == {"currency": "invalid_currency"}


async def test_settings_empty_currency_means_auto(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Clearing the currency goes back to automatic detection."""
    await _setup(hass, mock_entry)
    hass.states.async_set(PRICE_ENTITY, "80", {"unit_of_measurement": "CHF"})
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**SETTINGS_INPUT, "currency": "  "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert mock_entry.options[CONF_SETTINGS]["currency"] is None
    state = hass.states.get("sensor.rsu_tracker_unvested_value")
    assert state.attributes["unit_of_measurement"] == "CHF"


async def test_settings_without_currency_field(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The currency field is optional."""
    await _setup(hass, mock_entry)
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], SETTINGS_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "currency" not in mock_entry.options[CONF_SETTINGS]
