"""The RSU Tracker integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_CURRENCY,
    CONF_GRANTS,
    CONF_SETTINGS,
    DOMAIN,
    LEGACY_CONF_PRECISION,
)
from .coordinator import (
    RsuTrackerConfigEntry,
    RsuTrackerCoordinator,
    currency_issue_id,
    grants_from_entry,
    load_grants,
    new_grant_subentry,
    rate_store,
)
from .services import async_setup_services

PLATFORMS: list[Platform] = [Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration (register services)."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RsuTrackerConfigEntry) -> bool:
    """Set up RSU Tracker from a config entry."""
    coordinator = RsuTrackerCoordinator(hass, entry)
    await coordinator.async_load_last_rate()
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_start_tracking()
    entry.runtime_data = coordinator

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_migrate_entry(
    hass: HomeAssistant, entry: RsuTrackerConfigEntry
) -> bool:
    """Migrate old entries.

    1.1 -> 1.2: the currency is no longer asked at setup but detected from
    the price sensor. Drop the currency stored at setup; a currency forced
    later in the settings (options) is kept.

    1.2 -> 1.3: the "value decimals" setting is removed. The sensors publish
    the exact value and suggest a display precision of 0, which users change
    in the entity settings. Drop it from the data and the settings options.
    """
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        data = {k: v for k, v in entry.data.items() if k != CONF_CURRENCY}
        hass.config_entries.async_update_entry(entry, data=data, minor_version=2)
    if entry.minor_version < 3:
        data = {k: v for k, v in entry.data.items() if k != LEGACY_CONF_PRECISION}
        options = dict(entry.options)
        if CONF_SETTINGS in options:
            options[CONF_SETTINGS] = {
                k: v
                for k, v in options[CONF_SETTINGS].items()
                if k != LEGACY_CONF_PRECISION
            }
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, minor_version=3
        )
    if entry.minor_version < 4:
        # 1.3 -> 1.4: grants move from the options to "grant" subentries.
        existing = set(grants_from_entry(entry))
        for grant in load_grants(entry.options):
            if grant not in existing:
                existing.add(grant)
                hass.config_entries.async_add_subentry(entry, new_grant_subentry(grant))
        options = {k: v for k, v in entry.options.items() if k != CONF_GRANTS}
        hass.config_entries.async_update_entry(entry, options=options, minor_version=4)
    if entry.minor_version < 5:
        # 1.4 -> 1.5: settings move from the options to the data, edited by the
        # reconfigure flow. A cleared currency (None) means automatic.
        overrides = entry.options.get(CONF_SETTINGS, {})
        data = {**entry.data, **overrides}
        if data.get(CONF_CURRENCY) is None:
            data.pop(CONF_CURRENCY, None)
        options = {k: v for k, v in entry.options.items() if k != CONF_SETTINGS}
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, minor_version=5
        )
    return True


async def async_remove_entry(hass: HomeAssistant, entry: RsuTrackerConfigEntry) -> None:
    """Delete the stored exchange rate and repair issue of a removed entry."""
    await rate_store(hass, entry.entry_id).async_remove()
    ir.async_delete_issue(hass, DOMAIN, currency_issue_id(entry.entry_id))


async def async_unload_entry(hass: HomeAssistant, entry: RsuTrackerConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(
    hass: HomeAssistant, entry: RsuTrackerConfigEntry
) -> None:
    """Reload the entry when its options (grants, settings) change."""
    await hass.config_entries.async_reload(entry.entry_id)
