"""Config and options flows for the RSU Tracker integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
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
    CONF_PRECISION,
    CONF_PRICE_ENTITY,
    CONF_SCHEDULE,
    CONF_SETTINGS,
    CONF_VESTING_DAY,
    DEFAULT_NAME,
    DEFAULTS,
    DOMAIN,
)
from .coordinator import (
    dump_grants,
    get_plan,
    get_settings,
    load_grants,
    valid_currency,
)
from .grants import (
    GrantError,
    add_grant,
    grant_from_key,
    grant_key,
    parse_grant,
    remove_grant,
    replace_grant,
)
from .vesting import SCHEDULE_MODES, Grant, grant_status

CONF_GRANT = "grant"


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
        vol.Required(CONF_PRECISION): _number(0, 4),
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
        CONF_PRECISION,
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


def _grant_schema(grant: Grant | None = None) -> vol.Schema:
    date_key = (
        vol.Required(ATTR_DATE, default=grant.date.isoformat())
        if grant
        else vol.Required(ATTR_DATE)
    )
    total_key = (
        vol.Required(ATTR_TOTAL, default=grant.total)
        if grant
        else vol.Required(ATTR_TOTAL)
    )
    return vol.Schema(
        {
            date_key: selector.DateSelector(),
            total_key: selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )


def _grant_label(grant: Grant) -> str:
    return f"{grant.date.isoformat()} — {grant.total} RSU"


def _grant_options(grants: list[Grant]) -> list[selector.SelectOptionDict]:
    return [
        selector.SelectOptionDict(value=grant_key(g), label=_grant_label(g))
        for g in grants
    ]


class RsuTrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the setup flow."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> RsuTrackerOptionsFlow:
        """Return the options flow."""
        return RsuTrackerOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: name, price sensor, value decimals."""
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
            return self.async_create_entry(
                title=title, data={**self._data, **data}, options={CONF_GRANTS: []}
            )

        return self.async_show_form(
            step_id="plan",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_plan_schema()), DEFAULTS
            ),
        )


class RsuTrackerOptionsFlow(OptionsFlow):
    """Manage grants and settings."""

    def __init__(self) -> None:
        """Initialize the options flow."""
        self._editing: Grant | None = None

    @property
    def _grants(self) -> list[Grant]:
        return load_grants(self.config_entry.options)

    def _save(
        self, grants: list[Grant] | None = None, **changes: Any
    ) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        if grants is not None:
            options[CONF_GRANTS] = dump_grants(grants)
        options.update(changes)
        return self.async_create_entry(data=options)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the main menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "add_grant",
                "edit_grant",
                "remove_grant",
                "list_grants",
                "settings",
            ],
        )

    async def async_step_add_grant(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a grant."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                grant = parse_grant(user_input[ATTR_DATE], user_input[ATTR_TOTAL])
                return self._save(add_grant(self._grants, grant))
            except GrantError as err:
                errors["base"] = err.key
        return self.async_show_form(
            step_id="add_grant",
            data_schema=self.add_suggested_values_to_schema(
                _grant_schema(), user_input or {}
            ),
            errors=errors,
        )

    async def async_step_edit_grant(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the grant to edit."""
        grants = self._grants
        if not grants:
            return self.async_abort(reason="no_grants")
        if user_input is not None:
            self._editing = grant_from_key(user_input[CONF_GRANT])
            return await self.async_step_edit_grant_details()
        return self.async_show_form(
            step_id="edit_grant",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_GRANT): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=_grant_options(grants))
                    )
                }
            ),
        )

    async def async_step_edit_grant_details(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the date and total of the selected grant."""
        assert self._editing is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                new = parse_grant(user_input[ATTR_DATE], user_input[ATTR_TOTAL])
                return self._save(replace_grant(self._grants, self._editing, new))
            except GrantError as err:
                errors["base"] = err.key
        return self.async_show_form(
            step_id="edit_grant_details",
            data_schema=_grant_schema(self._editing),
            description_placeholders={"grant": _grant_label(self._editing)},
            errors=errors,
        )

    async def async_step_remove_grant(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Remove one or more grants."""
        grants = self._grants
        if not grants:
            return self.async_abort(reason="no_grants")
        if user_input is not None:
            for key in user_input.get(CONF_GRANTS, []):
                try:
                    grants = remove_grant(grants, grant_from_key(key))
                except GrantError:
                    continue
            return self._save(grants)
        return self.async_show_form(
            step_id="remove_grant",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_GRANTS): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=_grant_options(grants),
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    async def async_step_list_grants(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """List the grants and their status today, then go back to the menu."""
        if user_input is not None:
            return await self.async_step_init()

        plan = get_plan(get_settings(self.config_entry))
        today = dt_util.now().date()
        lines = []
        for grant in self._grants:
            status = grant_status(grant, today, plan)
            if status is None:
                detail = "—"
            else:
                detail = f"{status.elapsed}/{plan.periods} · {status.unvested}"
            lines.append(f"| {grant.date.isoformat()} | {grant.total} | {detail} |")
        rows = "\n".join(lines) if lines else "| — | | |"
        return self.async_show_form(
            step_id="list_grants",
            data_schema=vol.Schema({}),
            description_placeholders={"grants": rows, "count": str(len(lines))},
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the price sensor, precision, forced currency and plan."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _normalize(user_input)
            if not errors:
                return self._save(**{CONF_SETTINGS: data})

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
            step_id="settings",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )
