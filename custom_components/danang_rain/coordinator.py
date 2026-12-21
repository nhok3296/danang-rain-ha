"""DataUpdateCoordinator for Đà Nẵng Rain."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    DanangApiSnapshot,
    DanangRainApiClient,
    DanangRainApiError,
    FloodPoint,
    RainStation,
    RiverStation,
    haversine_km,
)
from .const import (
    CONF_FLOOD_WARNING_THRESHOLD,
    CONF_HEAVY_RAIN_THRESHOLD,
    CONF_MONITOR_MODE,
    CONF_RADIUS_KM,
    CONF_RIVER_WARNING_THRESHOLD,
    CONF_SCAN_INTERVAL,
    CONF_STATION_COUNT,
    DEFAULT_FLOOD_WARNING_THRESHOLD_CM,
    DEFAULT_HEAVY_RAIN_THRESHOLD_MM_H,
    DEFAULT_RADIUS_KM,
    DEFAULT_RIVER_WARNING_THRESHOLD_M,
    DEFAULT_SCAN_INTERVAL_MIN,
    DEFAULT_STATION_COUNT,
    DOMAIN,
    MODE_ALL,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class DanangRainData:
    """Processed data exposed to sensors and binary sensors."""

    home_lat: float
    home_lon: float
    radius_km: float
    station_count_limit: int
    last_update: datetime

    # Rain
    nearby_rain_stations: list[RainStation] = field(default_factory=list)
    nearest_rain: RainStation | None = None
    nearby_rain_max_10m_mm: float | None = None
    nearby_rain_max_1h_mm: float | None = None
    nearby_rain_max_today_mm: float | None = None
    nearby_rain_max_24h_mm: float | None = None

    # Flood
    nearby_flood_points: list[FloodPoint] = field(default_factory=list)
    nearest_flood: FloodPoint | None = None
    nearby_flood_max_cm: float | None = None
    nearby_flood_active_count: int = 0
    nearby_flood_monitored_count: int = 0

    # River water level
    nearby_river_stations: list[RiverStation] = field(default_factory=list)
    nearest_river: RiverStation | None = None

    # System / summary
    data_status: str = "ok"
    data_available: bool = True
    synthesis: dict[str, Any] = field(default_factory=dict)
    endpoint_errors: dict[str, str] = field(default_factory=dict)
    hourly_latest_time: str | None = None


def process_snapshot(
    snapshot: DanangApiSnapshot,
    home_lat: float,
    home_lon: float,
    radius_km: float,
    station_count: int,
    now: datetime | None = None,
) -> DanangRainData:
    """Filter and compute nearby rain, flood, and river metrics using Haversine."""
    # Rain stations within radius
    rain_in_radius: list[RainStation] = []
    for st in snapshot.rain_stations:
        dist = round(haversine_km(home_lat, home_lon, st.latitude, st.longitude), 2)
        if dist <= radius_km:
            st.distance_km = dist
            rain_in_radius.append(st)

    rain_in_radius.sort(key=lambda s: s.distance_km if s.distance_km is not None else 9999.0)
    selected_rain = rain_in_radius[:station_count]
    nearest_rain = selected_rain[0] if selected_rain else None

    def _max_valid(attr: str) -> float | None:
        vals = [getattr(s, attr) for s in selected_rain if getattr(s, attr) is not None]
        return max(vals) if vals else None

    # Flood points within radius
    flood_in_radius: list[FloodPoint] = []
    for fp in snapshot.flood_points:
        dist = round(haversine_km(home_lat, home_lon, fp.latitude, fp.longitude), 2)
        if dist <= radius_km:
            fp.distance_km = dist
            flood_in_radius.append(fp)

    flood_in_radius.sort(key=lambda p: p.distance_km if p.distance_km is not None else 9999.0)
    nearest_flood = flood_in_radius[0] if flood_in_radius else None
    nearby_flood_max_cm = (
        max(p.water_level_cm for p in flood_in_radius) if flood_in_radius else None
    )
    nearby_flood_active_count = sum(1 for p in flood_in_radius if p.is_flooded)

    # River stations within radius
    river_in_radius: list[RiverStation] = []
    for rs in snapshot.river_stations:
        dist = round(haversine_km(home_lat, home_lon, rs.latitude, rs.longitude), 2)
        if dist <= radius_km:
            rs.distance_km = dist
            river_in_radius.append(rs)

    river_in_radius.sort(key=lambda r: r.distance_km if r.distance_km is not None else 9999.0)
    nearest_river = river_in_radius[0] if river_in_radius else None

    has_any_nearby = bool(selected_rain or flood_in_radius or river_in_radius)
    if snapshot.endpoint_errors:
        status = "partial_error" if has_any_nearby else "error"
    elif not has_any_nearby:
        status = "no_nearby_stations"
    else:
        status = "ok"

    return DanangRainData(
        home_lat=home_lat,
        home_lon=home_lon,
        radius_km=radius_km,
        station_count_limit=station_count,
        last_update=now or datetime.now(timezone.utc),
        nearby_rain_stations=selected_rain,
        nearest_rain=nearest_rain,
        nearby_rain_max_10m_mm=_max_valid("rain_10m_mm"),
        nearby_rain_max_1h_mm=_max_valid("rain_1h_mm"),
        nearby_rain_max_today_mm=_max_valid("rain_today_mm"),
        nearby_rain_max_24h_mm=_max_valid("rain_24h_mm"),
        nearby_flood_points=flood_in_radius,
        nearest_flood=nearest_flood,
        nearby_flood_max_cm=nearby_flood_max_cm,
        nearby_flood_active_count=nearby_flood_active_count,
        nearby_flood_monitored_count=len(flood_in_radius),
        nearby_river_stations=river_in_radius,
        nearest_river=nearest_river,
        data_status=status,
        data_available=bool(selected_rain or flood_in_radius or river_in_radius),
        synthesis=snapshot.synthesis,
        endpoint_errors=snapshot.endpoint_errors,
        hourly_latest_time=snapshot.hourly_latest_time,
    )


class DanangRainCoordinator(DataUpdateCoordinator[DanangRainData]):
    """Coordinator managing periodic updates from muangap-api.danang.gov.vn."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.config_entry = entry
        scan_minutes = self._get_opt(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MIN)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=int(scan_minutes)),
        )
        session = async_get_clientsession(hass)
        self.client = DanangRainApiClient(session)

    def _get_opt(self, key: str, default: Any) -> Any:
        if key in self.config_entry.options:
            return self.config_entry.options[key]
        return self.config_entry.data.get(key, default)

    @property
    def radius_km(self) -> float:
        return float(self._get_opt(CONF_RADIUS_KM, DEFAULT_RADIUS_KM))

    @property
    def station_count(self) -> int:
        return int(self._get_opt(CONF_STATION_COUNT, DEFAULT_STATION_COUNT))

    @property
    def heavy_rain_threshold(self) -> float:
        return float(
            self._get_opt(CONF_HEAVY_RAIN_THRESHOLD, DEFAULT_HEAVY_RAIN_THRESHOLD_MM_H)
        )

    @property
    def flood_warning_threshold(self) -> float:
        return float(
            self._get_opt(CONF_FLOOD_WARNING_THRESHOLD, DEFAULT_FLOOD_WARNING_THRESHOLD_CM)
        )

    @property
    def river_warning_threshold(self) -> float:
        return float(
            self._get_opt(CONF_RIVER_WARNING_THRESHOLD, DEFAULT_RIVER_WARNING_THRESHOLD_M)
        )

    @property
    def monitor_mode(self) -> str:
        return str(self._get_opt(CONF_MONITOR_MODE, MODE_ALL))

    async def _async_update_data(self) -> DanangRainData:
        """Fetch latest data from muangap.danang.gov.vn and process near zone.home."""
        home_state = self.hass.states.get("zone.home")
        if home_state and "latitude" in home_state.attributes and "longitude" in home_state.attributes:
            home_lat = float(home_state.attributes["latitude"])
            home_lon = float(home_state.attributes["longitude"])
        else:
            home_lat = float(self.hass.config.latitude)
            home_lon = float(self.hass.config.longitude)

        try:
            snapshot = await self.client.fetch_all_data()
        except DanangRainApiError as err:
            raise UpdateFailed(f"Lỗi kết nối API Đà Nẵng Rain: {err}") from err

        return process_snapshot(
            snapshot=snapshot,
            home_lat=home_lat,
            home_lon=home_lon,
            radius_km=self.radius_km,
            station_count=self.station_count,
        )
