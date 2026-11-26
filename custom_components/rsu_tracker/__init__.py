"""The RSU Tracker integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import (
    RsuTrackerConfigEntry,
    RsuTrackerCoordinator,
    currency_issue_id,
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
