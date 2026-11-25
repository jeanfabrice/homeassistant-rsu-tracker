"""Config and options flows for the RSU Tracker integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from .const import (
    ATTR_DATE,
    ATTR_TOTAL,
    CONF_CURRENCY,
    CONF_FIRST_MONTH,
    CONF_INTERVAL_MONTHS,
    CONF_PERIODS,
    CONF_PRICE_ENTITY,
    CONF_SCHEDULE,
    CONF_SETTINGS,
    CONF_VESTING_DAY,
    DEFAULT_NAME,
    DEFAULTS,
    DOMAIN,
    SUBENTRY_GRANT,
)
from .coordinator import (
    get_settings,
    grant_subentry_data,
    grants_from_entry,
    valid_currency,
)
from .grants import GrantError, add_grant, parse_grant
from .vesting import SCHEDULE_MODES, Grant


def _number(minimum: int, maximum: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum, max=maximum, step=1, mode=selector.NumberSelectorMode.BOX
        )
    )


def _price_schema() -> dict[vol.Marker, Any]:
    return {
        vol.Required(CONF_PRICE_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor")
        ),
    }


def _plan_schema() -> dict[vol.Marker, Any]:
    return {
        vol.Required(CONF_PERIODS): _number(1, 400),
        vol.Required(CONF_INTERVAL_MONTHS): _number(1, 120),
        vol.Required(CONF_SCHEDULE): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(SCHEDULE_MODES),
                translation_key=CONF_SCHEDULE,
                mode=selector.SelectSelectorMode.LIST,
            )
        ),
        vol.Required(CONF_VESTING_DAY): _number(1, 31),
        vol.Required(CONF_FIRST_MONTH): _number(1, 12),
    }


def _normalize(user_input: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Coerce numbers to int and validate the currency."""
    data = dict(user_input)
    errors: dict[str, str] = {}
    for key in (
        CONF_PERIODS,
        CONF_INTERVAL_MONTHS,
        CONF_VESTING_DAY,
        CONF_FIRST_MONTH,
    ):
        if key in data:
            data[key] = int(data[key])
    if CONF_CURRENCY in data:
        # Empty means "detect automatically" (see coordinator.resolve_currency).
        raw = str(data[CONF_CURRENCY] or "").strip()
        data[CONF_CURRENCY] = valid_currency(raw) if raw else None
        if raw and data[CONF_CURRENCY] is None:
            errors[CONF_CURRENCY] = "invalid_currency"
    return data, errors


def _grant_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(ATTR_DATE): selector.DateSelector(),
            vol.Required(ATTR_TOTAL): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )


class RsuTrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the setup flow."""

    VERSION = 1
    MINOR_VERSION = 4

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> RsuTrackerOptionsFlow:
        """Return the options flow."""
        return RsuTrackerOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Grants are subentries of the instance."""
        return {SUBENTRY_GRANT: GrantSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: name and price sensor."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _normalize(user_input)
            if not errors:
                self._data = data
                return await self.async_step_plan()

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=DEFAULT_NAME): selector.TextSelector(),
                **_price_schema(),
            }
        )
        suggested = {**DEFAULTS, **(user_input or {})}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_plan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: vesting plan parameters."""
        if user_input is not None:
            data, _ = _normalize(user_input)
            title = str(self._data.pop(CONF_NAME, DEFAULT_NAME)).strip() or DEFAULT_NAME
            return self.async_create_entry(title=title, data={**self._data, **data})

        return self.async_show_form(
            step_id="plan",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_plan_schema()), DEFAULTS
            ),
        )


class GrantSubentryFlow(ConfigSubentryFlow):
    """Add or edit a grant (a subentry of the instance)."""

    def _other_grants(self, exclude: str | None = None) -> list[Grant]:
        entry = self._get_entry()
        return [
            grant
            for subentry_id, grant in grants_from_entry(entry, with_ids=True)
            if subentry_id != exclude
        ]

    def _validate(
        self, user_input: dict[str, Any], exclude: str | None = None
    ) -> tuple[Grant | None, dict[str, str]]:
        try:
            grant = parse_grant(user_input[ATTR_DATE], user_input[ATTR_TOTAL])
            add_grant(self._other_grants(exclude), grant)
        except GrantError as err:
            return None, {"base": err.key}
        return grant, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a grant."""
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        errors: dict[str, str] = {}
        if user_input is not None:
            grant, errors = self._validate(user_input)
            if grant is not None:
                return self.async_create_entry(**grant_subentry_data(grant))
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _grant_schema(), user_input or {}
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edit the date or total of a grant."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            grant, errors = self._validate(user_input, exclude=subentry.subentry_id)
            if grant is not None:
                return self.async_update_and_abort(
                    self._get_entry(), subentry, **grant_subentry_data(grant)
                )
        current = {**subentry.data, **(user_input or {})}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(_grant_schema(), current),
            description_placeholders={"grant": subentry.title},
            errors=errors,
        )


class RsuTrackerOptionsFlow(OptionsFlow):
    """Change the settings (grants are managed as subentries)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the price sensor, forced currency and plan."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _normalize(user_input)
            if not errors:
                return self.async_create_entry(
                    data={**self.config_entry.options, CONF_SETTINGS: data}
                )

        schema = vol.Schema(
            {
                **_price_schema(),
                vol.Optional(CONF_CURRENCY): selector.TextSelector(),
                **_plan_schema(),
            }
        )
        suggested = {
            key: value
            for key, value in {
                **get_settings(self.config_entry),
                **(user_input or {}),
            }.items()
            if value is not None
        }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )
