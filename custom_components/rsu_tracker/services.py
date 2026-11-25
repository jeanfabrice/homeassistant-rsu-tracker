"""Services for the RSU Tracker integration."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DATE,
    ATTR_TOTAL,
    CONF_GRANTS,
    DOMAIN,
    SERVICE_ADD_GRANT,
    SERVICE_REMOVE_GRANT,
)
from .coordinator import dump_grants, load_grants
from .grants import GrantError, add_grant, parse_grant, remove_grant
from .vesting import Grant

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_DATE): cv.string,
        vol.Required(ATTR_TOTAL): vol.Any(int, float, cv.string),
    }
)


def _get_entry(hass: HomeAssistant, entry_id: str) -> ConfigEntry:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_found",
            translation_placeholders={"entry_id": entry_id},
        )
    return entry


def _update(
    hass: HomeAssistant,
    call: ServiceCall,
    change: Callable[[list[Grant], Grant], list[Grant]],
) -> None:
    entry = _get_entry(hass, call.data[ATTR_CONFIG_ENTRY_ID])
    try:
        grant = parse_grant(call.data[ATTR_DATE], call.data[ATTR_TOTAL])
        grants = change(load_grants(entry.options), grant)
    except GrantError as err:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key=err.key
        ) from err
    # The update listener reloads the entry, which recomputes the sensors.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_GRANTS: dump_grants(grants)}
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration services."""

    async def _add(call: ServiceCall) -> None:
        _update(hass, call, add_grant)

    async def _remove(call: ServiceCall) -> None:
        _update(hass, call, remove_grant)

    hass.services.async_register(DOMAIN, SERVICE_ADD_GRANT, _add, SERVICE_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_REMOVE_GRANT, _remove, SERVICE_SCHEMA)
