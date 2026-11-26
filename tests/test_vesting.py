"""Unit tests for the pure vesting logic (fictional data only)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from custom_components.rsu_tracker.vesting import (
    SCHEDULE_CALENDAR,
    SCHEDULE_GRANT,
    Grant,
    Plan,
    compute_value,
    elapsed_periods,
    grant_status,
    parse_price,
    parse_rate,
    summarize,
    to_number,
    unvested_units,
    vesting_dates,
)

REF = date(2026, 11, 24)
PLAN = Plan()
GRANT_PLAN = Plan(schedule=SCHEDULE_GRANT)

A = Grant(date(2022, 12, 8), 400)
B = Grant(date(2023, 12, 8), 350)
C = Grant(date(2025, 6, 8), 500)
D = Grant(date(2026, 6, 8), 480)
E = Grant(date(2027, 1, 15), 300)
GRANTS = [A, B, C, D, E]

BOTH_MODES = pytest.mark.parametrize(
    "plan", [PLAN, GRANT_PLAN], ids=["calendar", "grant"]
)


def reference_q(grant_date: date, today: date, periods: int, interval: int) -> int:
    """The reference formula from the specification."""
    months = (
        (today.year - grant_date.year) * 12
        + (today.month - grant_date.month)
        - (1 if today.day < grant_date.day else 0)
    )
    return min(max(months // interval, 0), periods)


# --------------------------------------------------------------------------
# Reference table on 2026-11-24
# --------------------------------------------------------------------------


@BOTH_MODES
@pytest.mark.parametrize(
    ("grant", "q", "unvested", "after", "next_units"),
    [
        (A, 15, 25, 0, 25),
        (B, 11, 110, 88, 22),
        (C, 5, 344, 313, 31),
        (D, 1, 450, 420, 30),
    ],
    ids=["A", "B", "C", "D"],
)
def test_reference_table(plan, grant, q, unvested, after, next_units):
    status = grant_status(grant, REF, plan)
    assert status is not None
    assert status.elapsed == q
    assert status.unvested == unvested
    assert unvested_units(grant.total, q + 1, plan.periods) == after
    assert status.next_units == next_units
    assert status.next_date == date(2026, 12, 8)


@BOTH_MODES
def test_future_grant_ignored(plan):
    assert grant_status(E, REF, plan) is None


@BOTH_MODES
def test_reference_summary(plan):
    summary = summarize(GRANTS, REF, plan)
    assert summary.unvested == 929
    assert summary.next_units == 108
    assert summary.next_date == date(2026, 12, 8)
    assert len(summary.grants) == 4


def test_reference_values():
    summary = summarize(GRANTS, REF, PLAN)
    price = parse_price("80.00")
    assert compute_value(summary.unvested, price) == Decimal("74320")
    assert compute_value(summary.next_units, price) == Decimal("8640")


@BOTH_MODES
def test_after_vesting(plan):
    summary = summarize(GRANTS, date(2026, 12, 8), plan)
    assert summary.unvested == 821
    assert summary.next_date == date(2027, 3, 8)
    # A is done; B 88->66 (22), C 313->282 (31), D 420->390 (30).
    assert summary.next_units == 22 + 31 + 30


# --------------------------------------------------------------------------
# Edge cases
# --------------------------------------------------------------------------


@BOTH_MODES
def test_day_before_and_vesting_day(plan):
    before = grant_status(A, date(2026, 12, 7), plan)
    assert before.elapsed == 15
    assert before.unvested == 25
    on_day = grant_status(A, date(2026, 12, 8), plan)
    assert on_day.elapsed == 16
    assert on_day.unvested == 0
    assert on_day.next_units == 0
    assert on_day.next_date is None


@BOTH_MODES
def test_grant_dated_today(plan):
    grant = Grant(REF, 160)
    status = grant_status(grant, REF, plan)
    assert status.elapsed == 0
    assert status.unvested == 160
    assert status.next_units == 10


def test_grant_dated_today_off_schedule_next_date():
    grant = Grant(REF, 160)
    assert grant_status(grant, REF, PLAN).next_date == date(2026, 12, 8)
    assert grant_status(grant, REF, GRANT_PLAN).next_date == date(2027, 2, 24)


@BOTH_MODES
def test_fully_vested_grant(plan):
    summary = summarize([Grant(date(2020, 3, 8), 400)], REF, plan)
    assert summary.unvested == 0
    assert summary.next_units == 0
    assert summary.next_date is None


@BOTH_MODES
def test_empty_grant_list(plan):
    summary = summarize([], REF, plan)
    assert summary.unvested == 0
    assert summary.next_units == 0
    assert summary.next_date is None
    assert summary.grants == ()


def test_only_future_grants():
    summary = summarize([E], REF, PLAN)
    assert summary == summarize([], REF, PLAN)


@BOTH_MODES
def test_year_rollover(plan):
    grant = Grant(date(2025, 12, 8), 160)
    assert elapsed_periods(grant.date, date(2026, 3, 7), plan) == 0
    assert elapsed_periods(grant.date, date(2026, 3, 8), plan) == 1
    assert grant_status(grant, date(2025, 12, 31), plan).next_date == date(2026, 3, 8)
    assert grant_status(grant, date(2026, 12, 31), plan).next_date == date(2027, 3, 8)


@pytest.mark.parametrize(
    ("grant_day", "expected"),
    [
        (
            date(2025, 8, 31),
            [
                date(2025, 11, 30),
                date(2026, 2, 28),
                date(2026, 5, 31),
                date(2026, 8, 31),
            ],
        ),
        (
            date(2023, 11, 30),
            [
                date(2024, 2, 29),
                date(2024, 5, 30),
                date(2024, 8, 30),
                date(2024, 11, 30),
            ],
        ),
        (
            date(2025, 11, 29),
            [
                date(2026, 2, 28),
                date(2026, 5, 29),
                date(2026, 8, 29),
                date(2026, 11, 29),
            ],
        ),
    ],
    ids=["31st", "30th-leap", "29th"],
)
def test_short_months_grant_mode(grant_day, expected):
    plan = Plan(periods=4, schedule=SCHEDULE_GRANT)
    dates = vesting_dates(grant_day, plan)
    assert dates == expected
    for vest in dates:
        q = elapsed_periods(grant_day, vest, plan)
        assert elapsed_periods(grant_day, vest - timedelta(days=1), plan) == q - 1


def test_short_months_calendar_mode():
    plan = Plan(periods=4, vesting_day=31, first_month=2)
    dates = vesting_dates(date(2025, 12, 1), plan)
    assert dates == [
        date(2026, 2, 28),
        date(2026, 5, 31),
        date(2026, 8, 31),
        date(2026, 11, 30),
    ]


def test_calendar_grant_off_schedule():
    # Granted between two vesting dates: the first vesting is the next
    # scheduled date strictly after the grant.
    assert vesting_dates(E.date, Plan(periods=2)) == [
        date(2027, 3, 8),
        date(2027, 6, 8),
    ]
    # Granted on a vesting date: that date does not count as a vesting.
    assert vesting_dates(date(2027, 3, 8), Plan(periods=1)) == [date(2027, 6, 8)]
    # Granted a day before a vesting date: vests the next day.
    assert vesting_dates(date(2027, 3, 7), Plan(periods=1)) == [date(2027, 3, 8)]


def test_different_next_dates_only_nearest_counts():
    grants = [Grant(date(2026, 6, 8), 160), Grant(date(2026, 7, 20), 320)]
    summary = summarize(grants, REF, GRANT_PLAN)
    assert summary.next_date == date(2026, 12, 8)
    assert summary.next_units == 10
    assert summary.unvested == 150 + 300


@pytest.mark.parametrize(
    ("periods", "interval", "today", "q", "unvested", "next_units", "next_date"),
    [
        (4, 12, date(2026, 11, 24), 3, 100, 100, date(2026, 12, 8)),
        (12, 1, date(2026, 11, 24), 12, 0, 0, None),
        (8, 6, date(2026, 11, 24), 7, 50, 50, date(2026, 12, 8)),
        (3, 2, date(2023, 3, 8), 1, 267, 133, date(2023, 4, 8)),
    ],
)
def test_non_standard_plans(
    periods, interval, today, q, unvested, next_units, next_date
):
    plan = Plan(periods=periods, interval_months=interval, schedule=SCHEDULE_GRANT)
    status = grant_status(A, today, plan)
    assert status.elapsed == q
    assert status.unvested == unvested
    assert status.next_units == next_units
    assert status.next_date == next_date


def test_calendar_plan_interval_not_dividing_year():
    plan = Plan(periods=3, interval_months=5, vesting_day=1, first_month=1)
    # Absolute schedule: month index 0 (Jan of year 0) every 5 months.
    dates = vesting_dates(date(2026, 1, 1), plan)
    assert [(d - date(2026, 1, 1)).days > 0 for d in dates] == [True] * 3
    months = [d.year * 12 + d.month - 1 for d in dates]
    assert all(m % 5 == 0 for m in months)
    assert months == sorted(months)
    assert months[1] - months[0] == 5


@pytest.mark.parametrize(
    "plan", [Plan(), GRANT_PLAN, Plan(periods=8, interval_months=6)]
)
def test_matches_reference_formula(plan):
    """For grants on a scheduled date, q follows the reference formula."""
    start = date(2020, 3, 8)
    grants = vesting_dates(
        start, Plan(periods=24, interval_months=plan.interval_months)
    )
    day = date(2020, 1, 1)
    while day < date(2031, 1, 1):
        for g in grants[::5]:
            if g <= day:
                expected = reference_q(g, day, plan.periods, plan.interval_months)
                assert elapsed_periods(g, day, plan) == expected, (g, day)
        day += timedelta(days=3)


@pytest.mark.parametrize(
    ("total", "q", "expected"),
    [
        (400, 15, 25),
        (350, 11, 110),
        (500, 5, 344),
        (480, 1, 450),
        (1, 15, 1),
        (1, 16, 0),
        (7, 0, 7),
    ],
)
def test_unvested_rounds_up(total, q, expected):
    assert unvested_units(total, q, 16) == expected


# --------------------------------------------------------------------------
# Price parsing and values
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "unknown",
        "unavailable",
        "0",
        "0.0",
        "-1",
        "-80.5",
        "abc",
        "",
        None,
        "nan",
        "inf",
        True,
    ],
)
def test_invalid_prices(raw):
    assert parse_price(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("80", Decimal("80")),
        ("80.00", Decimal("80.00")),
        (" 12.5 ", Decimal("12.5")),
        (3.25, Decimal("3.25")),
    ],
)
def test_valid_prices(raw, expected):
    assert parse_price(raw) == expected


def test_value_rounding():
    assert compute_value(3, Decimal("10.505")) == Decimal("31.515")
    assert compute_value(3, Decimal("10.505"), 0) == Decimal("32")
    assert compute_value(1, Decimal("10.5"), 0) == Decimal("11")
    assert compute_value(3, Decimal("10.505"), 2) == Decimal("31.52")
    assert to_number(Decimal("74320")) == 74320
    assert isinstance(to_number(Decimal("74320")), int)
    assert to_number(Decimal("31.52")) == 31.52


def test_plan_validation():
    with pytest.raises(ValueError):
        Plan(periods=0)
    with pytest.raises(ValueError):
        Plan(interval_months=0)
    with pytest.raises(ValueError):
        Plan(schedule="weekly")
    with pytest.raises(ValueError):
        Plan(vesting_day=32)
    with pytest.raises(ValueError):
        Plan(first_month=13)
    assert Plan().schedule == SCHEDULE_CALENDAR


def test_parse_rate():
    assert parse_rate("0.92") == Decimal("0.92")
    assert parse_rate("1.25", invert=True) == Decimal("0.8")
    for raw in ("unknown", "unavailable", "0", "-1", "abc", None):
        assert parse_rate(raw) is None
        assert parse_rate(raw, invert=True) is None


def test_value_with_rate():
    # 929 RSUs at 80.00 USD, 0.9 EUR per USD.
    assert compute_value(929, Decimal("80.00"), rate=Decimal("0.9")) == Decimal("66888")
    assert compute_value(108, Decimal("80"), rate=Decimal("0.8")) == Decimal("6912")
