"""Grant input validation shared by the options flow and the services.

No Home Assistant dependency.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from .vesting import Grant


class GrantError(ValueError):
    """Invalid grant input. ``key`` is the translation key of the error."""

    def __init__(self, key: str) -> None:
        """Initialize the error."""
        super().__init__(key)
        self.key = key


def parse_grant(raw_date: object, raw_total: object) -> Grant:
    """Validate a date and a strictly positive integer total."""
    if isinstance(raw_date, date):
        grant_date = raw_date
    else:
        try:
            grant_date = date.fromisoformat(str(raw_date).strip())
        except ValueError as err:
            raise GrantError("invalid_date") from err

    if isinstance(raw_total, bool):
        raise GrantError("invalid_total")
    if isinstance(raw_total, float):
        if not raw_total.is_integer():
            raise GrantError("invalid_total")
        total = int(raw_total)
    else:
        try:
            total = int(str(raw_total).strip())
        except ValueError as err:
            raise GrantError("invalid_total") from err
    if total < 1:
        raise GrantError("invalid_total")
    return Grant(grant_date, total)


def add_grant(grants: Iterable[Grant], grant: Grant) -> list[Grant]:
    """Return the grants with ``grant`` added; reject exact duplicates."""
    current = list(grants)
    if grant in current:
        raise GrantError("duplicate_grant")
    return sorted([*current, grant])
