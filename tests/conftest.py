"""Shared fixtures (fictional data only)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rsu_tracker.const import (
    CONF_FIRST_MONTH,
    CONF_GRANTS,
    CONF_INTERVAL_MONTHS,
    CONF_PERIODS,
    CONF_PRECISION,
    CONF_PRICE_ENTITY,
    CONF_SCHEDULE,
    CONF_VESTING_DAY,
    DOMAIN,
)

PRICE_ENTITY = "sensor.fictional_share_price"
USD = {"unit_of_measurement": "USD"}

FICTIONAL_GRANTS = [
    {"date": "2022-12-08", "total": 400},
    {"date": "2023-12-08", "total": 350},
    {"date": "2025-06-08", "total": 500},
    {"date": "2026-06-08", "total": 480},
    {"date": "2027-01-15", "total": 300},
]

ENTRY_DATA = {
    CONF_PRICE_ENTITY: PRICE_ENTITY,
    CONF_PRECISION: 0,
    CONF_PERIODS: 16,
    CONF_INTERVAL_MONTHS: 3,
    CONF_SCHEDULE: "calendar",
    CONF_VESTING_DAY: 8,
    CONF_FIRST_MONTH: 3,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> Generator[None]:
    """Enable custom integrations in all tests."""
    yield


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    """A config entry with the fictional grants."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        minor_version=2,
        data=dict(ENTRY_DATA),
        options={CONF_GRANTS: [dict(g) for g in FICTIONAL_GRANTS]},
    )
