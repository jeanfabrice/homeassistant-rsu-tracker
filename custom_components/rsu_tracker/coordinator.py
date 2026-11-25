"""Recompute coordinator for RSU Tracker.

There is no polling: the data is recomputed when the price sensor changes,
shortly after local midnight, at startup and when the options change (the
entry is reloaded).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import logging
from types import MappingProxyType
from typing import Any, Literal, overload

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import (
    ATTR_DATE,
    ATTR_TOTAL,
    CONF_CURRENCY,
    CONF_FIRST_MONTH,
    CONF_GRANTS,
    CONF_INTERVAL_MONTHS,
    CONF_PERIODS,
    CONF_PRICE_ENTITY,
    CONF_SCHEDULE,
    CONF_SETTINGS,
    CONF_VESTING_DAY,
    DEFAULT_CURRENCY,
    DEFAULTS,
    DOMAIN,
    MIDNIGHT_HOUR,
    MIDNIGHT_MINUTE,
    MIDNIGHT_SECOND,
    SUBENTRY_GRANT,
)
from .vesting import Grant, Plan, Summary, parse_price, summarize

_LOGGER = logging.getLogger(__name__)

type RsuTrackerConfigEntry = ConfigEntry[RsuTrackerCoordinator]


@dataclass(frozen=True, slots=True)
class RsuTrackerData:
    """Computed state shared by all entities."""

    today: date
    summary: Summary
    price: Decimal | None
    currency: str


# --------------------------------------------------------------------------
# Settings and grants stored in the config entry
# --------------------------------------------------------------------------


def get_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the effective settings: defaults, setup data, then overrides."""
    return {**DEFAULTS, **entry.data, **entry.options.get(CONF_SETTINGS, {})}


def valid_currency(value: object) -> str | None:
    """Return ``value`` as an ISO 4217 code, or ``None`` if it is not one."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return cv.currency(value.strip().upper())
    except vol.Invalid:
        return None


def get_plan(settings: Mapping[str, Any]) -> Plan:
    """Build the vesting plan from settings."""
    return Plan(
        periods=int(settings[CONF_PERIODS]),
        interval_months=int(settings[CONF_INTERVAL_MONTHS]),
        schedule=str(settings[CONF_SCHEDULE]),
        vesting_day=int(settings[CONF_VESTING_DAY]),
        first_month=int(settings[CONF_FIRST_MONTH]),
    )


def load_grants(options: Mapping[str, Any]) -> list[Grant]:
    """Read grants stored in the options (legacy, used by the migration)."""
    return sorted(
        Grant(date.fromisoformat(item[ATTR_DATE]), int(item[ATTR_TOTAL]))
        for item in options.get(CONF_GRANTS, [])
    )


@overload
def grants_from_entry(
    entry: ConfigEntry, with_ids: Literal[False] = False
) -> list[Grant]: ...
@overload
def grants_from_entry(
    entry: ConfigEntry, with_ids: Literal[True]
) -> list[tuple[str, Grant]]: ...
def grants_from_entry(
    entry: ConfigEntry, with_ids: bool = False
) -> list[Grant] | list[tuple[str, Grant]]:
    """Return the grants of an entry (its "grant" subentries), by date."""
    items = sorted(
        (
            (
                sub.subentry_id,
                Grant(
                    date.fromisoformat(sub.data[ATTR_DATE]), int(sub.data[ATTR_TOTAL])
                ),
            )
            for sub in entry.subentries.values()
            if sub.subentry_type == SUBENTRY_GRANT
        ),
        key=lambda item: item[1],
    )
    if with_ids:
        return items
    return [grant for _, grant in items]


def grant_label(grant: Grant) -> str:
    """Title of a grant subentry, shown in the integration page."""
    return f"{grant.date.isoformat()} — {grant.total} RSU"


def grant_subentry_data(grant: Grant) -> dict[str, Any]:
    """Title, data and unique ID of a grant subentry."""
    return {
        "title": grant_label(grant),
        "data": {ATTR_DATE: grant.date.isoformat(), ATTR_TOTAL: grant.total},
        "unique_id": f"{grant.date.isoformat()}|{grant.total}",
    }


def new_grant_subentry(grant: Grant) -> ConfigSubentry:
    """Build a new grant subentry (services, migration)."""
    values = grant_subentry_data(grant)
    return ConfigSubentry(
        subentry_type=SUBENTRY_GRANT,
        title=values["title"],
        data=MappingProxyType(values["data"]),
        unique_id=values["unique_id"],
    )


# --------------------------------------------------------------------------
# Coordinator
# --------------------------------------------------------------------------


class RsuTrackerCoordinator(DataUpdateCoordinator[RsuTrackerData]):
    """Compute RSU figures from the grants and the price sensor."""

    config_entry: RsuTrackerConfigEntry

    def __init__(self, hass: HomeAssistant, entry: RsuTrackerConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,
        )
        self.settings = get_settings(entry)
        self.plan = get_plan(self.settings)
        self.grants = grants_from_entry(entry)
        self.price_entity: str = self.settings[CONF_PRICE_ENTITY]

    def compute(self) -> RsuTrackerData:
        """Compute the current data (synchronous, no I/O)."""
        today = dt_util.now().date()
        state = self.hass.states.get(self.price_entity)
        price = parse_price(state.state if state is not None else None)
        return RsuTrackerData(
            today=today,
            summary=summarize(self.grants, today, self.plan),
            price=price,
            currency=self.resolve_currency(state),
        )

    def resolve_currency(self, state: State | None) -> str:
        """Return the currency of the values.

        In order: the currency forced in the settings, the unit of the price
        sensor (its state, then its entity registry entry), the currency of
        the Home Assistant configuration, then USD. Units that are not ISO
        4217 codes (for example "$") are skipped.
        """
        candidates: list[object] = [self.settings.get(CONF_CURRENCY)]
        if state is not None:
            candidates.append(state.attributes.get(ATTR_UNIT_OF_MEASUREMENT))
        if entry := er.async_get(self.hass).async_get(self.price_entity):
            candidates.append(entry.unit_of_measurement)
        candidates.append(self.hass.config.currency)
        for candidate in candidates:
            if currency := valid_currency(candidate):
                return currency
        return DEFAULT_CURRENCY

    async def _async_update_data(self) -> RsuTrackerData:
        """Return freshly computed data."""
        return self.compute()

    @callback
    def async_recompute(self) -> None:
        """Recompute and push the data to the entities."""
        self.async_set_updated_data(self.compute())

    @callback
    def async_start_tracking(self) -> None:
        """Track the price sensor and local midnight."""

        @callback
        def _price_changed(event: Event[EventStateChangedData]) -> None:
            self.async_recompute()

        @callback
        def _midnight(now: datetime) -> None:
            self.async_recompute()

        entry = self.config_entry
        entry.async_on_unload(
            async_track_state_change_event(
                self.hass, [self.price_entity], _price_changed
            )
        )
        entry.async_on_unload(
            async_track_time_change(
                self.hass,
                _midnight,
                hour=MIDNIGHT_HOUR,
                minute=MIDNIGHT_MINUTE,
                second=MIDNIGHT_SECOND,
            )
        )
