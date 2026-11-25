"""Tests for the add_grant and remove_grant services."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rsu_tracker.const import DOMAIN

from .conftest import PRICE_ENTITY, grants_of


@pytest.fixture
async def loaded_entry(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the fictional entry."""
    hass.states.async_set(PRICE_ENTITY, "80")
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    return mock_entry


async def test_services_registered(hass: HomeAssistant, loaded_entry) -> None:
    """Both services exist."""
    assert hass.services.has_service(DOMAIN, "add_grant")
    assert hass.services.has_service(DOMAIN, "remove_grant")


async def test_add_and_remove(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """A grant added by service can be removed by service."""
    await hass.services.async_call(
        DOMAIN,
        "add_grant",
        {"config_entry_id": loaded_entry.entry_id, "date": "2024-03-08", "total": 160},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert {"date": "2024-03-08", "total": 160} in grants_of(loaded_entry)
    assert hass.states.get("sensor.rsu_tracker_unvested_rsus") is not None

    await hass.services.async_call(
        DOMAIN,
        "remove_grant",
        {
            "config_entry_id": loaded_entry.entry_id,
            "date": "2024-03-08",
            "total": "160",
        },
        blocking=True,
    )
    await hass.async_block_till_done()
    assert {"date": "2024-03-08", "total": 160} not in grants_of(loaded_entry)
    assert len(grants_of(loaded_entry)) == 5


@pytest.mark.parametrize(
    ("service", "data", "key"),
    [
        ("add_grant", {"date": "2022-12-08", "total": 400}, "duplicate_grant"),
        ("add_grant", {"date": "2024-03-08", "total": -1}, "invalid_total"),
        ("add_grant", {"date": "2024-03-08", "total": 2.5}, "invalid_total"),
        ("add_grant", {"date": "not a date", "total": 10}, "invalid_date"),
        ("remove_grant", {"date": "2022-12-08", "total": 401}, "grant_not_found"),
    ],
)
async def test_service_errors(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, service, data, key
) -> None:
    """Invalid calls raise a translated validation error."""
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            service,
            {"config_entry_id": loaded_entry.entry_id, **data},
            blocking=True,
        )
    assert err.value.translation_key == key
    assert len(grants_of(loaded_entry)) == 5


async def test_unknown_entry(hass: HomeAssistant, loaded_entry) -> None:
    """An unknown entry ID is rejected."""
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "add_grant",
            {"config_entry_id": "nope", "date": "2024-03-08", "total": 10},
            blocking=True,
        )
    assert err.value.translation_key == "entry_not_found"
