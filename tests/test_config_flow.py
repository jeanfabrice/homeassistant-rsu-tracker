"""Tests for the config flow, grant subentry flows and options flow."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rsu_tracker.const import DOMAIN

from .conftest import ENTRY_DATA, PRICE_ENTITY, grants_of

UNVESTED_UNITS = "sensor.rsu_tracker_unvested_rsus"

SETTINGS_INPUT = {
    "price_entity": PRICE_ENTITY,
    "periods": 16,
    "interval_months": 3,
    "schedule": "calendar",
    "vesting_day": 8,
    "first_month": 3,
    "conversion": {},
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
    assert entry.minor_version == 5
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
# Reconfigure flow: settings
# --------------------------------------------------------------------------


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, user_input):
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


async def test_no_options_flow(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Settings are changed by reconfiguring, not by an options flow."""
    await _setup(hass, mock_entry)
    assert not mock_entry.supports_options


async def test_reconfigure(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Reconfiguring updates the data, keeps the grants and reloads."""
    await _setup(hass, mock_entry)
    hass.states.async_set("sensor.other_price", "50")
    result = await _reconfigure(
        hass,
        mock_entry,
        {
            **SETTINGS_INPUT,
            "price_entity": "sensor.other_price",
            "currency": "eur",
            "schedule": "grant",
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert mock_entry.data["currency"] == "EUR"
    assert mock_entry.data["schedule"] == "grant"
    assert mock_entry.data["price_entity"] == "sensor.other_price"
    assert len(grants_of(mock_entry)) == 5
    state = hass.states.get("sensor.rsu_tracker_unvested_value")
    assert state.attributes["unit_of_measurement"] == "EUR"
    assert state.attributes["price_entity"] == "sensor.other_price"
    assert state.attributes["price"] == 50
    units = int(hass.states.get(UNVESTED_UNITS).state)
    assert float(state.state) == units * 50


async def test_reconfigure_invalid_currency(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The reconfigure step validates the currency."""
    await _setup(hass, mock_entry)
    result = await _reconfigure(
        hass, mock_entry, {**SETTINGS_INPUT, "currency": "dollars"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"currency": "invalid_currency"}


@pytest.mark.parametrize("currency", [{}, {"currency": "  "}], ids=["absent", "blank"])
async def test_reconfigure_currency_auto(
    hass: HomeAssistant, mock_entry: MockConfigEntry, currency
) -> None:
    """An empty currency removes a forced currency: detection applies again."""
    mock_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_entry, data={**mock_entry.data, "currency": "JPY"}
    )
    hass.states.async_set(PRICE_ENTITY, "80", {"unit_of_measurement": "CHF"})
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    result = await _reconfigure(hass, mock_entry, {**SETTINGS_INPUT, **currency})
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert "currency" not in mock_entry.data
    state = hass.states.get("sensor.rsu_tracker_unvested_value")
    assert state.attributes["unit_of_measurement"] == "CHF"


async def test_reconfigure_conversion(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The conversion section stores the target currency and rate sensor."""
    await _setup(hass, mock_entry)
    hass.states.async_set("sensor.usd_eur", "0.9")
    result = await _reconfigure(
        hass,
        mock_entry,
        {
            **SETTINGS_INPUT,
            "conversion": {
                "target_currency": "eur",
                "rate_entity": "sensor.usd_eur",
                "rate_invert": False,
            },
        },
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    assert mock_entry.data["target_currency"] == "EUR"
    assert mock_entry.data["rate_entity"] == "sensor.usd_eur"
    assert mock_entry.data["rate_invert"] is False

    # The form shows the stored conversion when reopened.
    result = await mock_entry.start_reconfigure_flow(hass)
    schema = result["data_schema"].schema
    conversion = schema[next(k for k in schema if k == "conversion")]
    suggested = {
        str(key): key.description["suggested_value"]
        for key in conversion.schema.schema
        if key.description and "suggested_value" in key.description
    }
    assert suggested["target_currency"] == "EUR"
    assert suggested["rate_entity"] == "sensor.usd_eur"

    # Clearing the display currency removes the whole conversion.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {**SETTINGS_INPUT, "conversion": {"rate_entity": "sensor.usd_eur"}},
    )
    assert result["type"] is FlowResultType.ABORT
    await hass.async_block_till_done()
    for key in ("target_currency", "rate_entity", "rate_invert"):
        assert key not in mock_entry.data


@pytest.mark.parametrize(
    ("conversion", "errors"),
    [
        ({"target_currency": "EUR"}, {"rate_entity": "rate_entity_required"}),
        (
            {"target_currency": "euro", "rate_entity": "sensor.usd_eur"},
            {"target_currency": "invalid_currency"},
        ),
    ],
)
async def test_reconfigure_conversion_errors(
    hass: HomeAssistant, mock_entry: MockConfigEntry, conversion, errors
) -> None:
    """A target currency needs a valid code and a rate sensor."""
    await _setup(hass, mock_entry)
    result = await _reconfigure(
        hass, mock_entry, {**SETTINGS_INPUT, "conversion": conversion}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors
