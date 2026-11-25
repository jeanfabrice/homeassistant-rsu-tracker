"""Tests for the config and options flows."""

from __future__ import annotations

from datetime import datetime

from freezegun.api import FrozenDateTimeFactory
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rsu_tracker.const import CONF_GRANTS, CONF_SETTINGS, DOMAIN

from .conftest import ENTRY_DATA, PRICE_ENTITY


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    hass.states.async_set(PRICE_ENTITY, "80")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _open_options(hass: HomeAssistant, entry: MockConfigEntry, step: str):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


# --------------------------------------------------------------------------
# Config flow
# --------------------------------------------------------------------------


async def test_user_flow(hass: HomeAssistant) -> None:
    """The two setup steps create an entry with the defaults."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "My RSUs",
            "price_entity": PRICE_ENTITY,
            "precision": 0.0,
        },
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
    assert result["options"] == {CONF_GRANTS: []}
    await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids("sensor")) == 5


# --------------------------------------------------------------------------
# Options flow: grants
# --------------------------------------------------------------------------


async def test_add_grant(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Adding a grant stores it sorted and reloads the sensors."""
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "add_grant")
    assert result["step_id"] == "add_grant"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"date": "2024-03-08", "total": 160.0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    grants = mock_entry.options[CONF_GRANTS]
    assert {"date": "2024-03-08", "total": 160} in grants
    assert [g["date"] for g in grants] == sorted(g["date"] for g in grants)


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
    result = await _open_options(hass, mock_entry, "add_grant")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


@pytest.mark.parametrize(
    "user_input",
    [{"date": "2024-03-08", "total": 0}, {"date": "2024-02-30", "total": 10}],
)
async def test_add_grant_rejected_by_selectors(
    hass: HomeAssistant, mock_entry: MockConfigEntry, user_input
) -> None:
    """The form selectors already reject a zero total or an impossible date."""
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "add_grant")
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(result["flow_id"], user_input)


async def test_edit_grant(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """A grant can be edited."""
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "edit_grant")
    assert result["step_id"] == "edit_grant"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grant": "2026-06-08|480"}
    )
    assert result["step_id"] == "edit_grant_details"
    assert result["description_placeholders"] == {"grant": "2026-06-08 — 480 RSU"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"date": "2026-06-08", "total": 640}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    grants = mock_entry.options[CONF_GRANTS]
    assert {"date": "2026-06-08", "total": 640} in grants
    assert {"date": "2026-06-08", "total": 480} not in grants
    assert len(grants) == 5


async def test_edit_grant_duplicate(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Editing into an existing grant is rejected."""
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "edit_grant")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grant": "2026-06-08|480"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"date": "2022-12-08", "total": 400}
    )
    assert result["errors"] == {"base": "duplicate_grant"}


async def test_remove_grants(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Several grants can be removed at once."""
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "remove_grant")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grants": ["2022-12-08|400", "2027-01-15|300"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert [g["date"] for g in mock_entry.options[CONF_GRANTS]] == [
        "2023-12-08",
        "2025-06-08",
        "2026-06-08",
    ]
    assert hass.states.get("sensor.rsu_tracker_unvested_rsus") is not None


@pytest.mark.parametrize("step", ["edit_grant", "remove_grant"])
async def test_no_grants_abort(
    hass: HomeAssistant, mock_entry: MockConfigEntry, step: str
) -> None:
    """Edit and remove abort when there is no grant."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        data=dict(ENTRY_DATA),
        options={CONF_GRANTS: []},
    )
    await _setup(hass, entry)
    mock_entry = entry
    result = await _open_options(hass, mock_entry, step)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_grants"


async def test_list_grants(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The list shows each grant with its status, then returns to the menu."""
    freezer.move_to(
        dt_util.as_utc(
            datetime(2026, 11, 24, 12, tzinfo=dt_util.get_default_time_zone())
        )
    )
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "list_grants")
    assert result["type"] is FlowResultType.FORM
    placeholders = result["description_placeholders"]
    assert placeholders["count"] == "5"
    assert "| 2022-12-08 | 400 | 15/16 · 25 |" in placeholders["grants"]
    assert "| 2027-01-15 | 300 | — |" in placeholders["grants"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.MENU


# --------------------------------------------------------------------------
# Options flow: settings
# --------------------------------------------------------------------------


async def test_settings(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Settings override the setup data and keep the grants."""
    await _setup(hass, mock_entry)
    hass.states.async_set("sensor.other_price", "50")
    result = await _open_options(hass, mock_entry, "settings")
    assert result["step_id"] == "settings"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "price_entity": "sensor.other_price",
            "currency": "EUR",
            "precision": 2,
            "periods": 16,
            "interval_months": 3,
            "schedule": "grant",
            "vesting_day": 8,
            "first_month": 3,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert mock_entry.options[CONF_SETTINGS]["currency"] == "EUR"
    assert mock_entry.options[CONF_SETTINGS]["schedule"] == "grant"
    assert len(mock_entry.options[CONF_GRANTS]) == 5
    state = hass.states.get("sensor.rsu_tracker_unvested_value")
    assert state.attributes["unit_of_measurement"] == "EUR"
    assert state.attributes["price_entity"] == "sensor.other_price"


async def test_settings_invalid_currency(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The settings step validates the currency too."""
    await _setup(hass, mock_entry)
    result = await _open_options(hass, mock_entry, "settings")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "price_entity": PRICE_ENTITY,
            "currency": "dollars",
            "precision": 0,
            "periods": 16,
            "interval_months": 3,
            "schedule": "calendar",
            "vesting_day": 8,
            "first_month": 3,
        },
    )
    assert result["errors"] == {"currency": "invalid_currency"}


async def test_settings_empty_currency_means_auto(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Clearing the currency goes back to automatic detection."""
    await _setup(hass, mock_entry)
    hass.states.async_set(PRICE_ENTITY, "80", {"unit_of_measurement": "CHF"})
    result = await _open_options(hass, mock_entry, "settings")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "price_entity": PRICE_ENTITY,
            "currency": "  ",
            "precision": 0,
            "periods": 16,
            "interval_months": 3,
            "schedule": "calendar",
            "vesting_day": 8,
            "first_month": 3,
        },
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
    result = await _open_options(hass, mock_entry, "settings")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "price_entity": PRICE_ENTITY,
            "precision": 0,
            "periods": 16,
            "interval_months": 3,
            "schedule": "calendar",
            "vesting_day": 8,
            "first_month": 3,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "currency" not in mock_entry.options[CONF_SETTINGS]
