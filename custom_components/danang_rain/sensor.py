"""Sensor platform for Đà Nẵng Rain."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfLength, UnitOfPrecipitationDepth
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN, MODE_ALL, MODE_RAIN_AND_FLOOD
from .coordinator import DanangRainCoordinator, DanangRainData


@dataclass(frozen=True, kw_only=True)
class DanangRainSensorDescription(SensorEntityDescription):
    """Describes a Đà Nẵng Rain sensor entity."""

    object_id: str
    value_fn: Callable[[DanangRainData], Any]
    attrs_fn: Callable[[DanangRainData], dict[str, Any]] | None = None
    group: str = "rain"  # "rain" | "flood" | "river" | "system"


def _rain_attrs(data: DanangRainData) -> dict[str, Any]:
    if not data.nearest_rain:
        return {
            "status": "no_nearby_stations",
            "radius_km": data.radius_km,
            "is_cached": data.using_cached_data,
            "cache_age_minutes": data.cache_age_minutes,
        }
    st = data.nearest_rain
    return {
        "station_id": st.station_id,
        "station_code": st.code,
        "station_name": st.name,
        "district": st.district or st.area,
        "distance_km": st.distance_km,
        "rain_10m_mm": st.rain_10m_mm,
        "rain_1h_mm": st.rain_1h_mm,
        "rain_today_mm": st.rain_today_mm,
        "rain_24h_mm": st.rain_24h_mm,
        "intensity_code": st.intensity_code,
        "intensity_label": st.intensity_label,
        "latest_report_time": st.latest_report_time,
        "is_cached": data.using_cached_data,
        "cache_age_minutes": data.cache_age_minutes,
        "nearby_stations": [
            {
                "name": s.name,
                "distance_km": s.distance_km,
                "rain_10m_mm": s.rain_10m_mm,
                "rain_1h_mm": s.rain_1h_mm,
                "rain_24h_mm": s.rain_24h_mm,
            }
            for s in data.nearby_rain_stations
        ],
    }


def _flood_attrs(data: DanangRainData) -> dict[str, Any]:
    if not data.nearest_flood:
        return {
            "status": "no_nearby_stations",
            "radius_km": data.radius_km,
            "is_cached": data.using_cached_data,
            "cache_age_minutes": data.cache_age_minutes,
        }
    fp = data.nearest_flood
    return {
        "point_id": fp.point_id,
        "name": fp.name,
        "source": fp.source,
        "address": fp.address,
        "district": fp.district,
        "distance_km": fp.distance_km,
        "water_level_cm": fp.water_level_cm,
        "is_flooded": fp.is_flooded,
        "monitored_count": data.nearby_flood_monitored_count,
        "active_flood_count": data.nearby_flood_active_count,
        "is_cached": data.using_cached_data,
        "cache_age_minutes": data.cache_age_minutes,
    }


def _river_attrs(data: DanangRainData) -> dict[str, Any]:
    if not data.nearest_river:
        return {
            "status": "no_nearby_stations",
            "radius_km": data.radius_km,
            "is_cached": data.using_cached_data,
            "cache_age_minutes": data.cache_age_minutes,
        }
    rs = data.nearest_river
    return {
        "station_id": rs.station_id,
        "station_code": rs.code,
        "name": rs.name,
        "area": rs.area,
        "district": rs.district,
        "address": rs.address,
        "distance_km": rs.distance_km,
        "water_level_m": rs.water_level_m,
        "is_cached": data.using_cached_data,
        "cache_age_minutes": data.cache_age_minutes,
    }


SENSOR_DESCRIPTIONS: tuple[DanangRainSensorDescription, ...] = (
    # Rain group
    DanangRainSensorDescription(
        key="rain_nearest",
        object_id="danang_rain_nearest",
        name="Lượng mưa gần nhất (10 phút)",
        icon="mdi:weather-rainy",
        device_class=SensorDeviceClass.PRECIPITATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        value_fn=lambda d: d.nearest_rain.rain_10m_mm if d.nearest_rain else None,
        attrs_fn=_rain_attrs,
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_nearest_name",
        object_id="danang_rain_nearest_name",
        name="Tên trạm mưa gần nhất",
        icon="mdi:map-marker",
        value_fn=lambda d: d.nearest_rain.name if d.nearest_rain else "Không có trạm trong bán kính",
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_intensity",
        object_id="danang_rain_intensity",
        name="Mức độ mưa gần nhất",
        icon="mdi:weather-partly-rainy",
        value_fn=lambda d: d.nearest_rain.intensity_label if d.nearest_rain else "Không có dữ liệu",
        attrs_fn=lambda d: {
            "intensity_code": d.nearest_rain.intensity_code if d.nearest_rain else None,
            "station_name": d.nearest_rain.name if d.nearest_rain else None,
            "is_cached": d.using_cached_data,
            "cache_age_minutes": d.cache_age_minutes,
        },
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_nearest_distance",
        object_id="danang_rain_nearest_distance",
        name="Khoảng cách trạm mưa gần nhất",
        icon="mdi:map-marker-distance",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda d: d.nearest_rain.distance_km if d.nearest_rain else None,
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_nearby_max",
        object_id="danang_rain_nearby_max",
        name="Lượng mưa lớn nhất quanh nhà (10 phút)",
        icon="mdi:weather-pouring",
        device_class=SensorDeviceClass.PRECIPITATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        value_fn=lambda d: d.nearby_rain_max_10m_mm,
        attrs_fn=lambda d: {
            "max_10m_mm": d.nearby_rain_max_10m_mm,
            "max_1h_mm": d.nearby_rain_max_1h_mm,
            "max_today_mm": d.nearby_rain_max_today_mm,
            "max_24h_mm": d.nearby_rain_max_24h_mm,
        },
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_nearby_station_count",
        object_id="danang_rain_nearby_station_count",
        name="Số trạm mưa trong bán kính",
        icon="mdi:counter",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: len(d.nearby_rain_stations),
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_1h",
        object_id="danang_rain_1h",
        name="Lượng mưa 1 giờ gần nhất",
        icon="mdi:weather-rainy",
        device_class=SensorDeviceClass.PRECIPITATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        value_fn=lambda d: d.nearest_rain.rain_1h_mm if d.nearest_rain else None,
        attrs_fn=lambda d: {
            "nearby_max_1h_mm": d.nearby_rain_max_1h_mm,
            "latest_report_time": d.hourly_latest_time,
        },
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_today",
        object_id="danang_rain_today",
        name="Lượng mưa tích lũy trong ngày",
        icon="mdi:cup-water",
        device_class=SensorDeviceClass.PRECIPITATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        value_fn=lambda d: d.nearest_rain.rain_today_mm if d.nearest_rain else None,
        attrs_fn=lambda d: {
            "nearby_max_today_mm": d.nearby_rain_max_today_mm,
            "rain_24h_mm": d.nearest_rain.rain_24h_mm if d.nearest_rain else None,
        },
        group="rain",
    ),
    DanangRainSensorDescription(
        key="rain_24h",
        object_id="danang_rain_24h",
        name="Lượng mưa 24 giờ gần nhất",
        icon="mdi:weather-rainy",
        device_class=SensorDeviceClass.PRECIPITATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        value_fn=lambda d: d.nearest_rain.rain_24h_mm if d.nearest_rain else None,
        attrs_fn=lambda d: {"nearby_max_24h_mm": d.nearby_rain_max_24h_mm},
        group="rain",
    ),
    # Flood group
    DanangRainSensorDescription(
        key="flood_nearest",
        object_id="danang_flood_nearest",
        name="Mức ngập gần nhất",
        icon="mdi:home-flood",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.CENTIMETERS,
        value_fn=lambda d: d.nearest_flood.water_level_cm if d.nearest_flood else None,
        attrs_fn=_flood_attrs,
        group="flood",
    ),
    DanangRainSensorDescription(
        key="flood_nearest_name",
        object_id="danang_flood_nearest_name",
        name="Tên điểm đo ngập gần nhất",
        icon="mdi:map-marker-alert",
        value_fn=lambda d: d.nearest_flood.name if d.nearest_flood else "Không có điểm ngập trong bán kính",
        group="flood",
    ),
    DanangRainSensorDescription(
        key="flood_nearest_distance",
        object_id="danang_flood_nearest_distance",
        name="Khoảng cách điểm ngập gần nhất",
        icon="mdi:map-marker-distance",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        value_fn=lambda d: d.nearest_flood.distance_km if d.nearest_flood else None,
        group="flood",
    ),
    DanangRainSensorDescription(
        key="flood_nearby_max",
        object_id="danang_flood_nearby_max",
        name="Mức ngập lớn nhất quanh nhà",
        icon="mdi:waves-arrow-up",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.CENTIMETERS,
        value_fn=lambda d: d.nearby_flood_max_cm,
        group="flood",
    ),
    DanangRainSensorDescription(
        key="flood_nearby_count",
        object_id="danang_flood_nearby_count",
        name="Số điểm đang ngập quanh nhà",
        icon="mdi:alert-octagon",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.nearby_flood_active_count,
        attrs_fn=lambda d: {"monitored_points_in_radius": d.nearby_flood_monitored_count},
        group="flood",
    ),
    # River water level group
    DanangRainSensorDescription(
        key="river_level_nearest",
        object_id="danang_river_level_nearest",
        name="Mực nước sông gần nhất",
        icon="mdi:waves",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.METERS,
        value_fn=lambda d: d.nearest_river.water_level_m if d.nearest_river else None,
        attrs_fn=_river_attrs,
        group="river",
    ),
    DanangRainSensorDescription(
        key="river_level_nearest_name",
        object_id="danang_river_level_nearest_name",
        name="Tên trạm mực nước sông gần nhất",
        icon="mdi:map-marker",
        value_fn=lambda d: d.nearest_river.name if d.nearest_river else "Không có trạm sông trong bán kính",
        group="river",
    ),
    # System group
    DanangRainSensorDescription(
        key="data_last_update",
        object_id="danang_data_last_update",
        name="Thời gian cập nhật dữ liệu Đà Nẵng Rain",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.last_update,
        group="system",
    ),
    DanangRainSensorDescription(
        key="data_status",
        object_id="danang_data_status",
        name="Trạng thái dữ liệu Đà Nẵng Rain",
        icon="mdi:information-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.data_status,
        attrs_fn=lambda d: {
            "api_online": d.api_online,
            "using_cached_data": d.using_cached_data,
            "cached_endpoints": d.cached_endpoints,
            "consecutive_failures": d.consecutive_failures,
            "cache_age_minutes": d.cache_age_minutes,
            "last_error": d.last_error,
            "endpoint_errors": d.endpoint_errors,
            "synthesis": d.synthesis,
            "radius_km": d.radius_km,
            "home_lat": d.home_lat,
            "home_lon": d.home_lon,
        },
        group="system",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Đà Nẵng Rain sensors based on a config entry."""
    coordinator: DanangRainCoordinator = hass.data[DOMAIN][entry.entry_id]
    mode = coordinator.monitor_mode

    allowed_groups = {"rain", "system"}
    if mode in (MODE_ALL, MODE_RAIN_AND_FLOOD):
        allowed_groups.add("flood")
    if mode == MODE_ALL:
        allowed_groups.add("river")

    entities = [
        DanangRainSensor(coordinator, entry, desc)
        for desc in SENSOR_DESCRIPTIONS
        if desc.group in allowed_groups
    ]
    async_add_entities(entities)


class DanangRainSensor(CoordinatorEntity[DanangRainCoordinator], SensorEntity):
    """Representation of a Đà Nẵng Rain sensor."""

    entity_description: DanangRainSensorDescription
    _attr_attribution = ATTRIBUTION

    def __init__(
        self,
        coordinator: DanangRainCoordinator,
        entry: ConfigEntry,
        description: DanangRainSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self.entity_id = f"sensor.{description.object_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="TP. Đà Nẵng (muangap.danang.gov.vn)",
            model="Hệ thống theo dõi Mưa Ngập",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        """Return True if coordinator has valid data."""
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional attributes."""
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
