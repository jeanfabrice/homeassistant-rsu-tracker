"""Shared fixtures (fictional data only)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rsu_tracker.const import (
    CONF_FIRST_MONTH,
    CONF_INTERVAL_MONTHS,
    CONF_PERIODS,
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


def grant_subentry(grant: dict) -> dict:
    """Subentry data of a fictional grant."""
    return {
        "subentry_type": "grant",
        "title": f"{grant['date']} — {grant['total']} RSU",
        "data": dict(grant),
        "unique_id": f"{grant['date']}|{grant['total']}",
    }


def grants_of(entry) -> list[dict]:
    """The grants of an entry, as sorted plain dicts."""
    return sorted(
        (dict(sub.data) for sub in entry.subentries.values()),
        key=lambda g: (g["date"], g["total"]),
    )


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    """A config entry with the fictional grants."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="RSU Tracker",
        minor_version=5,
        data=dict(ENTRY_DATA),
        subentries_data=[grant_subentry(g) for g in FICTIONAL_GRANTS],
    )
