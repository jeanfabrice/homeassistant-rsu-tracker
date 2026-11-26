"""Sensors for the RSU Tracker integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN, UNIT_RSU
from .coordinator import RsuTrackerConfigEntry, RsuTrackerCoordinator, RsuTrackerData
from .vesting import compute_value, to_number

PARALLEL_UPDATES = 0

ATTR_PRICE = "price"
ATTR_PRICE_ENTITY = "price_entity"
ATTR_RSU = "rsu"
ATTR_NEXT_DATE = "next_vesting_date"
ATTR_SOURCE_CURRENCY = "source_currency"
ATTR_EXCHANGE_RATE = "exchange_rate"
ATTR_EXCHANGE_RATE_ENTITY = "exchange_rate_entity"
ATTR_EXCHANGE_RATE_UPDATED = "exchange_rate_updated"


@dataclass(frozen=True, kw_only=True)
class RsuSensorDescription(SensorEntityDescription):
    """Describe an RSU Tracker sensor."""

    units_fn: Callable[[RsuTrackerData], int | None] = lambda _: None
    date_fn: Callable[[RsuTrackerData], date | None] | None = None
    is_value: bool = False


def _next_units(data: RsuTrackerData) -> int | None:
    return data.summary.next_units if data.summary.next_date is not None else None


SENSORS: tuple[RsuSensorDescription, ...] = (
    RsuSensorDescription(
        key="unvested_value",
        translation_key="unvested_value",
        device_class=SensorDeviceClass.MONETARY,
        # Home Assistant only accepts the "total" state class for monetary
        # sensors ("measurement" is rejected with a warning).
        state_class=SensorStateClass.TOTAL,
        # The state is the exact value; only the display is rounded to the
        # unit by default. Users change it in the entity settings.
        suggested_display_precision=0,
        units_fn=lambda data: data.summary.unvested,
        is_value=True,
    ),
    RsuSensorDescription(
        key="next_vesting_value",
        translation_key="next_vesting_value",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=0,
        units_fn=_next_units,
        is_value=True,
    ),
    RsuSensorDescription(
        key="unvested_units",
        translation_key="unvested_units",
        native_unit_of_measurement=UNIT_RSU,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        units_fn=lambda data: data.summary.unvested,
    ),
    RsuSensorDescription(
        key="next_vesting_units",
        translation_key="next_vesting_units",
        native_unit_of_measurement=UNIT_RSU,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        units_fn=_next_units,
    ),
    RsuSensorDescription(
        key="next_vesting_date",
        translation_key="next_vesting_date",
        device_class=SensorDeviceClass.DATE,
        date_fn=lambda data: data.summary.next_date,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RsuTrackerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(RsuSensor(coordinator, desc) for desc in SENSORS)


class RsuSensor(CoordinatorEntity[RsuTrackerCoordinator], SensorEntity):
    """An RSU Tracker sensor."""

    _attr_has_entity_name = True
    entity_description: RsuSensorDescription

    def __init__(
        self, coordinator: RsuTrackerCoordinator, description: RsuSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=DEFAULT_NAME,
            model="RSU vesting calculator",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Value sensors use the displayed currency (converted or not)."""
        if self.entity_description.is_value:
            return self.coordinator.data.currency
        return self.entity_description.native_unit_of_measurement

    @property
    def available(self) -> bool:
        """Value sensors are unavailable without a usable price or rate."""
        if not super().available:
            return False
        if self.entity_description.is_value:
            data = self.coordinator.data
            return data.price is not None and data.rate is not None
        return True

    @property
    def native_value(self) -> int | float | date | None:
        """Return the sensor state."""
        data = self.coordinator.data
        desc = self.entity_description
        if desc.date_fn is not None:
            return desc.date_fn(data)
        units = desc.units_fn(data)
        if not desc.is_value:
            return units
        if units is None or data.price is None or data.rate is None:
            return None
        return to_number(compute_value(units, data.price, rate=data.rate))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose the price used and the RSU count on value sensors."""
        if not self.entity_description.is_value:
            return None
        data = self.coordinator.data
        attrs: dict[str, Any] = {
            ATTR_PRICE: to_number(data.price) if data.price is not None else None,
            ATTR_PRICE_ENTITY: self.coordinator.price_entity,
            ATTR_RSU: self.entity_description.units_fn(data),
        }
        if self.entity_description.key == "next_vesting_value":
            next_date = data.summary.next_date
            attrs[ATTR_NEXT_DATE] = next_date.isoformat() if next_date else None
        if data.converting:
            # The price stays in the source currency; the state is converted.
            attrs[ATTR_SOURCE_CURRENCY] = data.source_currency
            attrs[ATTR_EXCHANGE_RATE] = (
                float(data.rate) if data.rate is not None else None
            )
            attrs[ATTR_EXCHANGE_RATE_ENTITY] = self.coordinator.rate_entity
            attrs[ATTR_EXCHANGE_RATE_UPDATED] = (
                data.rate_updated.isoformat() if data.rate_updated else None
            )
        return attrs
