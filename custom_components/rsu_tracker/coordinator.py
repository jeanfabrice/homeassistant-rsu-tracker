"""Recompute coordinator for RSU Tracker.

There is no polling: the data is recomputed when the price sensor or the
exchange rate sensor changes, shortly after local midnight, at startup and
when grants or settings change (the entry is reloaded).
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
from homeassistant.helpers import (
    config_validation as cv,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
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
    CONF_RATE_ENTITY,
    CONF_RATE_INVERT,
    CONF_SCHEDULE,
    CONF_TARGET_CURRENCY,
    CONF_VESTING_DAY,
    DEFAULT_CURRENCY,
    DEFAULTS,
    DOMAIN,
    MIDNIGHT_HOUR,
    MIDNIGHT_MINUTE,
    MIDNIGHT_SECOND,
    STORAGE_VERSION,
    SUBENTRY_GRANT,
)
from .vesting import Grant, Plan, Summary, parse_price, parse_rate, summarize

_LOGGER = logging.getLogger(__name__)

type RsuTrackerConfigEntry = ConfigEntry[RsuTrackerCoordinator]


@dataclass(frozen=True, slots=True)
class RsuTrackerData:
    """Computed state shared by all entities."""

    today: date
    summary: Summary
    price: Decimal | None
    currency: str
    """Currency of the values: the target currency when converting."""
    source_currency: str
    """Currency of the price sensor."""
    rate: Decimal | None = Decimal(1)
    """Factor from the source to the displayed currency; ``None`` if unknown."""
    rate_updated: datetime | None = None
    """When the rate sensor last reported the rate in use (conversion only)."""

    @property
    def converting(self) -> bool:
        """Whether the values are converted to another currency."""
        return self.currency != self.source_currency


# --------------------------------------------------------------------------
# Settings and grants stored in the config entry
# --------------------------------------------------------------------------


def get_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the effective settings: defaults, then the entry data."""
    return {**DEFAULTS, **entry.data}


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


def currency_issue_id(entry_id: str) -> str:
    """ID of the repair issue raised when the price currency is guessed."""
    return f"price_currency_unknown_{entry_id}"


def rate_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Storage of the last known exchange rate of an entry."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.rate")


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
        self.target_currency: str | None = valid_currency(
            self.settings.get(CONF_TARGET_CURRENCY)
        )
        self.rate_entity: str | None = self.settings.get(CONF_RATE_ENTITY)
        self.rate_invert = bool(self.settings.get(CONF_RATE_INVERT, False))
        self._store: Store[dict[str, Any]] = rate_store(hass, entry.entry_id)
        self._last_rate: dict[str, Any] | None = None

    async def async_load_last_rate(self) -> None:
        """Load the last known exchange rate saved before a restart."""
        self._last_rate = await self._store.async_load()

    def compute(self) -> RsuTrackerData:
        """Compute the current data (synchronous, no I/O)."""
        today = dt_util.now().date()
        state = self.hass.states.get(self.price_entity)
        price = parse_price(state.state if state is not None else None)
        source = self.resolve_currency(state)
        if price is not None:
            # Only judge the unit of a usable price state: an unavailable
            # sensor has no unit yet.
            self._update_currency_issue(state, source)
        currency, rate, rate_updated = self.resolve_rate(source)
        return RsuTrackerData(
            today=today,
            summary=summarize(self.grants, today, self.plan),
            price=price,
            currency=currency,
            source_currency=source,
            rate=rate,
            rate_updated=rate_updated,
        )

    def resolve_rate(self, source: str) -> tuple[str, Decimal | None, datetime | None]:
        """Return the displayed currency, the rate to apply and its date.

        Without a target currency, or when it equals the price currency,
        there is no conversion (rate 1). Otherwise the rate sensor is read;
        when it is unusable, the last known rate for the same source, target,
        sensor and direction is used, even after a restart. ``None`` means no
        rate has ever been read: the value sensors are then unavailable.
        """
        target = self.target_currency
        if target is None or target == source or self.rate_entity is None:
            return source, Decimal(1), None

        key = {
            "source": source,
            "target": target,
            "entity": self.rate_entity,
            "invert": self.rate_invert,
        }
        state = self.hass.states.get(self.rate_entity)
        rate = parse_rate(state.state if state else None, self.rate_invert)
        if rate is not None and state is not None:
            updated = state.last_reported
            self._remember_rate(key, rate, updated)
            return target, rate, updated

        last = self._last_rate
        if last and all(last.get(k) == v for k, v in key.items()):
            return (
                target,
                Decimal(last["rate"]),
                dt_util.parse_datetime(last.get("updated") or ""),
            )
        return target, None, None

    def _remember_rate(
        self, key: dict[str, Any], rate: Decimal, updated: datetime
    ) -> None:
        record = {**key, "rate": str(rate), "updated": updated.isoformat()}
        if record != self._last_rate:
            self._last_rate = record
            self._store.async_delay_save(lambda: record, 10)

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

    @callback
    def _update_currency_issue(self, state: State | None, source: str) -> None:
        """Raise a repair issue when the price currency is only guessed.

        This happens when no currency is forced and the unit of the price
        sensor is not an ISO 4217 code (for example "$", or no unit at all):
        the currency then falls back to the Home Assistant currency, which
        may be wrong. The issue is removed once the unit is a currency code
        or a currency is forced with the reconfigure flow.
        """
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
        needed = valid_currency(self.settings.get(CONF_CURRENCY)) is None and (
            valid_currency(unit) is None
        )
        issue_id = currency_issue_id(self.config_entry.entry_id)
        if not needed:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="price_currency_unknown",
            translation_placeholders={
                "entry_title": self.config_entry.title,
                "price_entity": self.price_entity,
                "unit": str(unit) if unit else "—",
                "currency": source,
            },
        )

    async def _async_update_data(self) -> RsuTrackerData:
        """Return freshly computed data."""
        return self.compute()

    @callback
    def async_recompute(self) -> None:
        """Recompute and push the data to the entities."""
        self.async_set_updated_data(self.compute())

    @callback
    def async_start_tracking(self) -> None:
        """Track the price and rate sensors and local midnight."""

        @callback
        def _source_changed(event: Event[EventStateChangedData]) -> None:
            self.async_recompute()

        @callback
        def _midnight(now: datetime) -> None:
            self.async_recompute()

        entry = self.config_entry
        entry.async_on_unload(
            async_track_state_change_event(
                self.hass,
                [e for e in (self.price_entity, self.rate_entity) if e],
                _source_changed,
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
