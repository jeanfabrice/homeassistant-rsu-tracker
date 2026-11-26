"""Pure RSU vesting logic.

This module has no Home Assistant dependency so it can be unit tested on its
own. All RSU arithmetic is done on integers; prices use ``Decimal``.

Vesting schedule
----------------
A grant of ``T`` RSUs vests ``1 / periods`` of its total every
``interval_months`` months, ``periods`` times.

Each grant vests on its own anniversaries: ``grant_date + k *
interval_months`` months, for ``k`` from 1 to ``periods``, on the day of the
month of the grant date. A grant dated 8 June with a 3-month interval vests on
8 September, 8 December, 8 March, 8 June, and so on. This is the reference
formula::

    months = (d.year - g.year) * 12 + (d.month - g.month) - (1 if d.day < g.day else 0)
    q      = min(max(months // interval_months, 0), periods)

Day-of-month rule
-----------------
When the grant day does not exist in a month (the 29th, 30th or 31st in a
shorter month), the vesting date is the **last day of that month**: a grant
on 31 August vests on 30 November and on 28 (or 29) February. Every date is
computed from the grant date, so the day does not drift: the following
vesting is back on the 31st when the month has one.

A quarter counts as vested on the vesting date itself.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

DEFAULT_PERIODS = 16
DEFAULT_INTERVAL_MONTHS = 3


@dataclass(frozen=True, slots=True)
class Plan:
    """Vesting plan parameters."""

    periods: int = DEFAULT_PERIODS
    interval_months: int = DEFAULT_INTERVAL_MONTHS

    def __post_init__(self) -> None:
        if self.periods < 1:
            raise ValueError("periods must be >= 1")
        if self.interval_months < 1:
            raise ValueError("interval_months must be >= 1")


@dataclass(frozen=True, slots=True, order=True)
class Grant:
    """An RSU grant: a date and a total number of RSUs."""

    date: date
    total: int


@dataclass(frozen=True, slots=True)
class GrantStatus:
    """State of one grant on a given day."""

    grant: Grant
    elapsed: int
    unvested: int
    next_date: date | None
    next_units: int


@dataclass(frozen=True, slots=True)
class Summary:
    """Aggregated result over all grants on a given day."""

    unvested: int
    next_date: date | None
    next_units: int
    grants: tuple[GrantStatus, ...] = field(default=())


# --------------------------------------------------------------------------
# Rounding
# --------------------------------------------------------------------------


def unvested_units(total: int, elapsed: int, periods: int) -> int:
    """Return the unvested RSUs of a grant after ``elapsed`` periods.

    ROUNDING ASSUMPTION: the result is always rounded **up** (ceil). This was
    inferred from real statements and is not confirmed by the plan
    documents. Change it here if your broker rounds differently.
    """
    remaining = periods - min(max(elapsed, 0), periods)
    # Integer ceil division: ceil(a / b) == -((-a) // b) for b > 0.
    return -((-total * remaining) // periods)


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------


def _month_date(month_index: int, day: int) -> date:
    """Build a date from an absolute month index, clamping the day."""
    year, month0 = divmod(month_index, 12)
    last_day = calendar.monthrange(year, month0 + 1)[1]
    return date(year, month0 + 1, min(day, last_day))


def _month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


def vesting_dates(grant_date: date, plan: Plan) -> list[date]:
    """Return the ``plan.periods`` vesting dates of a grant, in order.

    Date ``k`` is ``k * interval_months`` months after the grant date, on the
    grant day (clamped to the last day of shorter months).
    """
    start = _month_index(grant_date)
    return [
        _month_date(start + k * plan.interval_months, grant_date.day)
        for k in range(1, plan.periods + 1)
    ]


def elapsed_periods(grant_date: date, today: date, plan: Plan) -> int:
    """Return the number of vested periods ``q`` of a grant on ``today``."""
    return sum(1 for d in vesting_dates(grant_date, plan) if d <= today)


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------


def grant_status(grant: Grant, today: date, plan: Plan) -> GrantStatus | None:
    """Return the status of a grant, or ``None`` for a future grant."""
    if grant.date > today:
        return None
    dates = vesting_dates(grant.date, plan)
    elapsed = sum(1 for d in dates if d <= today)
    unvested = unvested_units(grant.total, elapsed, plan.periods)
    if elapsed >= plan.periods:
        return GrantStatus(grant, elapsed, unvested, None, 0)
    next_units = unvested - unvested_units(grant.total, elapsed + 1, plan.periods)
    return GrantStatus(grant, elapsed, unvested, dates[elapsed], next_units)


def summarize(grants: Iterable[Grant], today: date, plan: Plan) -> Summary:
    """Compute the unvested total and the next vesting over all grants.

    Future grants are ignored. The next vesting is the nearest vesting date
    among active grants; only the grants vesting on that date count.
    """
    statuses = tuple(
        s for g in sorted(grants) if (s := grant_status(g, today, plan)) is not None
    )
    unvested = sum(s.unvested for s in statuses)
    upcoming = [s.next_date for s in statuses if s.next_date is not None]
    if not upcoming:
        return Summary(unvested, None, 0, statuses)
    next_date = min(upcoming)
    next_units = sum(s.next_units for s in statuses if s.next_date == next_date)
    return Summary(unvested, next_date, next_units, statuses)


# --------------------------------------------------------------------------
# Price and values
# --------------------------------------------------------------------------


def parse_price(raw: object) -> Decimal | None:
    """Parse a price state. Return ``None`` if it is unusable.

    ``unknown``, ``unavailable``, non-numeric, non-finite and values <= 0 are
    all rejected so the value sensors become unavailable instead of 0.
    """
    if raw is None or isinstance(raw, bool):
        return None
    try:
        price = Decimal(str(raw).strip())
    except InvalidOperation:
        return None
    if not price.is_finite() or price <= 0:
        return None
    return price


def parse_rate(raw: object, invert: bool = False) -> Decimal | None:
    """Parse an exchange rate state, inverted if asked.

    The rate converts the source currency into the target currency
    (``value_target = value_source * rate``). A sensor giving the opposite
    direction (target -> source) is used with ``invert=True``. Unusable
    states return ``None``, like for prices.
    """
    rate = parse_price(raw)
    if rate is None:
        return None
    return Decimal(1) / rate if invert else rate


def compute_value(
    units: int,
    price: Decimal,
    precision: int | None = None,
    rate: Decimal = Decimal(1),
) -> Decimal:
    """Return ``units * price * rate``.

    ``rate`` converts the price currency into the displayed currency (1 when
    there is no conversion). The value is exact by default; the sensors
    publish it unrounded and only suggest a display precision. With
    ``precision``, it is rounded half up.
    """
    value = Decimal(units) * price * rate
    if precision is None:
        return value
    return value.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)


def to_number(value: Decimal) -> int | float:
    """Convert a Decimal to an int when it is integral, else a float."""
    if value == value.to_integral_value():
        return int(value)
    return float(value)
