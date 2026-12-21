"""Binary sensor platform for Đà Nẵng Rain."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN, MODE_ALL, MODE_RAIN_AND_FLOOD
from .coordinator import DanangRainCoordinator, DanangRainData


@dataclass(frozen=True, kw_only=True)
class DanangRainBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a Đà Nẵng Rain binary sensor entity."""

    object_id: str
    is_on_fn: Callable[[DanangRainData, DanangRainCoordinator], bool]
    attrs_fn: Callable[[DanangRainData, DanangRainCoordinator], dict[str, Any]] | None = None
    group: str = "rain"


def _is_raining(data: DanangRainData, _coord: DanangRainCoordinator) -> bool:
    """Return True if any nearby station currently records rainfall (> 0 mm in 10m)."""
    return data.nearby_rain_max_10m_mm is not None and data.nearby_rain_max_10m_mm > 0.0


def _is_heavy_rain(data: DanangRainData, coord: DanangRainCoordinator) -> bool:
    """Check if nearby rainfall exceeds configured heavy rain threshold (mm/h)."""
    threshold = coord.heavy_rain_threshold
    if data.nearby_rain_max_1h_mm is not None and data.nearby_rain_max_1h_mm >= threshold:
        return True
    # Also check 10-minute rate scaled to hourly equivalent if 10m rain is intense
    if data.nearby_rain_max_10m_mm is not None and (data.nearby_rain_max_10m_mm * 6.0) >= threshold:
        return True
    return False


def _is_flood_warning(data: DanangRainData, coord: DanangRainCoordinator) -> bool:
    """Check if actual flood depth/report exceeds threshold (never triggered by rain alone)."""
    if data.nearby_flood_max_cm is None:
        return False
    return data.nearby_flood_max_cm >= coord.flood_warning_threshold


def _is_river_warning(data: DanangRainData, coord: DanangRainCoordinator) -> bool:
    """Check if nearest river water level exceeds configured threshold."""
    if data.nearest_river is None:
        return False
    return data.nearest_river.water_level_m >= coord.river_warning_threshold


BINARY_SENSOR_DESCRIPTIONS: tuple[DanangRainBinarySensorDescription, ...] = (
    DanangRainBinarySensorDescription(
        key="raining",
        object_id="danang_raining",
        name="Đang có mưa Đà Nẵng",
        icon="mdi:weather-rainy",
        device_class=BinarySensorDeviceClass.MOISTURE,
        is_on_fn=_is_raining,
        attrs_fn=lambda d, c: {
            "nearest_rain_10m_mm": d.nearest_rain.rain_10m_mm if d.nearest_rain else None,
            "nearby_max_10m_mm": d.nearby_rain_max_10m_mm,
            "nearest_rain_1h_mm": d.nearest_rain.rain_1h_mm if d.nearest_rain else None,
            "intensity_label": d.nearest_rain.intensity_label if d.nearest_rain else None,
        },
        group="rain",
    ),
    DanangRainBinarySensorDescription(
        key="heavy_rain",
        object_id="danang_heavy_rain",
        name="Cảnh báo mưa lớn Đà Nẵng",
        icon="mdi:weather-pouring",
        device_class=BinarySensorDeviceClass.MOISTURE,
        is_on_fn=_is_heavy_rain,
        attrs_fn=lambda d, c: {
            "threshold_mm_h": c.heavy_rain_threshold,
            "nearby_max_1h_mm": d.nearby_rain_max_1h_mm,
            "nearby_max_10m_mm": d.nearby_rain_max_10m_mm,
        },
        group="rain",
    ),
    DanangRainBinarySensorDescription(
        key="flood_warning",
        object_id="danang_flood_warning",
        name="Cảnh báo ngập lụt Đà Nẵng",
        icon="mdi:home-flood",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=_is_flood_warning,
        attrs_fn=lambda d, c: {
            "threshold_cm": c.flood_warning_threshold,
            "nearby_flood_max_cm": d.nearby_flood_max_cm,
            "active_flood_count": d.nearby_flood_active_count,
        },
        group="flood",
    ),
    DanangRainBinarySensorDescription(
        key="river_level_warning",
        object_id="danang_river_level_warning",
        name="Cảnh báo mực nước sông Đà Nẵng",
        icon="mdi:waves-arrow-up",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=_is_river_warning,
        attrs_fn=lambda d, c: {
            "threshold_m": c.river_warning_threshold,
            "nearest_river_m": d.nearest_river.water_level_m if d.nearest_river else None,
            "nearest_river_name": d.nearest_river.name if d.nearest_river else None,
        },
        group="river",
    ),
    DanangRainBinarySensorDescription(
        key="rain_data_available",
        object_id="danang_rain_data_available",
        name="Dữ liệu Đà Nẵng Rain khả dụng",
        icon="mdi:cloud-check",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda d, c: c.last_update_success and d.data_available,
        attrs_fn=lambda d, c: {
            "data_status": d.data_status,
            "rain_stations_in_radius": len(d.nearby_rain_stations),
            "flood_points_in_radius": d.nearby_flood_monitored_count,
            "river_stations_in_radius": len(d.nearby_river_stations),
        },
        group="system",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Đà Nẵng Rain binary sensors."""
    coordinator: DanangRainCoordinator = hass.data[DOMAIN][entry.entry_id]
    mode = coordinator.monitor_mode

    allowed_groups = {"rain", "system"}
    if mode in (MODE_ALL, MODE_RAIN_AND_FLOOD):
        allowed_groups.add("flood")
    if mode == MODE_ALL:
        allowed_groups.add("river")

    entities = [
        DanangRainBinarySensor(coordinator, entry, desc)
        for desc in BINARY_SENSOR_DESCRIPTIONS
        if desc.group in allowed_groups
    ]
    async_add_entities(entities)


class DanangRainBinarySensor(
    CoordinatorEntity[DanangRainCoordinator], BinarySensorEntity
):
    """Representation of a Đà Nẵng Rain binary sensor."""

    entity_description: DanangRainBinarySensorDescription
    _attr_attribution = ATTRIBUTION

    def __init__(
        self,
        coordinator: DanangRainCoordinator,
        entry: ConfigEntry,
        description: DanangRainBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self.entity_id = f"binary_sensor.{description.object_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="TP. Đà Nẵng (muangap.danang.gov.vn)",
            model="Hệ thống theo dõi Mưa Ngập",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor is on."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.is_on_fn(
            self.coordinator.data, self.coordinator
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional state attributes."""
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(
            self.coordinator.data, self.coordinator
        )
