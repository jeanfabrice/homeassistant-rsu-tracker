"""Constants for the RSU Tracker integration."""

from __future__ import annotations

from typing import Final

from .vesting import DEFAULT_INTERVAL_MONTHS, DEFAULT_PERIODS

DOMAIN: Final = "rsu_tracker"
DEFAULT_NAME: Final = "RSU Tracker"

# Settings, stored in the config entry data (setup and reconfigure flows).
# CONF_CURRENCY is optional: only set to force a currency.
CONF_PRICE_ENTITY: Final = "price_entity"
CONF_CURRENCY: Final = "currency"
CONF_PERIODS: Final = "periods"
CONF_INTERVAL_MONTHS: Final = "interval_months"

# Optional currency conversion (reconfigure flow). When CONF_TARGET_CURRENCY
# is set and differs from the price currency, values are multiplied by the
# state of CONF_RATE_ENTITY (inverted when CONF_RATE_INVERT is true).
CONF_TARGET_CURRENCY: Final = "target_currency"
CONF_RATE_ENTITY: Final = "rate_entity"
CONF_RATE_INVERT: Final = "rate_invert"

# Last known exchange rate, kept across restarts (helpers.storage).
STORAGE_VERSION: Final = 1

# Grants are config subentries of this type.
SUBENTRY_GRANT: Final = "grant"

# Grant fields (subentry data, services).
ATTR_DATE: Final = "date"
ATTR_TOTAL: Final = "total"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"

DEFAULT_CURRENCY: Final = "USD"

# No default currency: it is detected (see coordinator.resolve_currency)
# unless forced in the settings. DEFAULT_CURRENCY is the last fallback.
DEFAULTS: Final[dict[str, object]] = {
    CONF_PERIODS: DEFAULT_PERIODS,
    CONF_INTERVAL_MONTHS: DEFAULT_INTERVAL_MONTHS,
}

SERVICE_ADD_GRANT: Final = "add_grant"
SERVICE_REMOVE_GRANT: Final = "remove_grant"

UNIT_RSU: Final = "RSU"

# Recompute shortly after local midnight so elapsed periods advance.
MIDNIGHT_HOUR: Final = 0
MIDNIGHT_MINUTE: Final = 0
MIDNIGHT_SECOND: Final = 5
