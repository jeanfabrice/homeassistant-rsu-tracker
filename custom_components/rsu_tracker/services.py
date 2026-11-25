"""Services for the RSU Tracker integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DATE,
    ATTR_TOTAL,
    DOMAIN,
    SERVICE_ADD_GRANT,
    SERVICE_REMOVE_GRANT,
)
from .coordinator import grants_from_entry, new_grant_subentry
from .grants import GrantError, add_grant, parse_grant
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


def _parse_call(hass: HomeAssistant, call: ServiceCall) -> tuple[ConfigEntry, Grant]:
    entry = _get_entry(hass, call.data[ATTR_CONFIG_ENTRY_ID])
    try:
        grant = parse_grant(call.data[ATTR_DATE], call.data[ATTR_TOTAL])
    except GrantError as err:
        raise _error(err.key) from err
    return entry, grant


def _error(key: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration services."""

    async def _add(call: ServiceCall) -> None:
        entry, grant = _parse_call(hass, call)
        try:
            add_grant(grants_from_entry(entry), grant)
        except GrantError as err:
            raise _error(err.key) from err
        # Subentry changes fire the update listener, which reloads the entry.
        hass.config_entries.async_add_subentry(entry, new_grant_subentry(grant))

    async def _remove(call: ServiceCall) -> None:
        entry, grant = _parse_call(hass, call)
        for subentry_id, existing in grants_from_entry(entry, with_ids=True):
            if existing == grant:
                hass.config_entries.async_remove_subentry(entry, subentry_id)
                return
        raise _error("grant_not_found")

    hass.services.async_register(DOMAIN, SERVICE_ADD_GRANT, _add, SERVICE_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_REMOVE_GRANT, _remove, SERVICE_SCHEMA)
