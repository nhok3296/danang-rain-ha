"""DataUpdateCoordinator for Đà Nẵng Rain."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    DanangApiSnapshot,
    DanangRainApiClient,
    DanangRainApiError,
    FloodPoint,
    RainStation,
    RiverStation,
    apply_hourly_to_rain_stations,
    haversine_km,
)
from .const import (
    CACHE_SAVE_MIN_INTERVAL_SEC,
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
    OUTAGE_LOG_REMINDER_CYCLES,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)


def _cache_storage_key(entry_id: str) -> str:
    """Return persistent storage key for a config entry."""
    return f"{DOMAIN}.{entry_id}"


async def async_remove_cache_store(hass: HomeAssistant, entry_id: str) -> None:
    """Delete persisted cache file when a config entry is removed."""
    store: Store[dict[str, Any]] = Store(
        hass, STORAGE_VERSION, _cache_storage_key(entry_id)
    )
    try:
        await store.async_remove()
    except Exception as err:  # pragma: no cover - defensive cleanup
        _LOGGER.debug("Failed to remove Đà Nẵng Rain cache store: %s", err)


def _parse_iso_utc(raw: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serialize_rain_station(st: RainStation) -> dict[str, Any]:
    data = asdict(st)
    data.pop("distance_km", None)
    return data


def _deserialize_rain_station(raw: dict[str, Any]) -> RainStation:
    return RainStation(
        station_id=str(raw["station_id"]),
        code=str(raw.get("code") or ""),
        name=str(raw["name"]),
        area=str(raw.get("area") or ""),
        district=str(raw.get("district") or ""),
        latitude=float(raw["latitude"]),
        longitude=float(raw["longitude"]),
        rain_10m_mm=raw.get("rain_10m_mm"),
        rain_24h_mm=raw.get("rain_24h_mm"),
        intensity_code=int(raw.get("intensity_code", 0)),
        intensity_label=str(raw.get("intensity_label") or "Không xác định"),
        rain_1h_mm=raw.get("rain_1h_mm"),
        rain_today_mm=raw.get("rain_today_mm"),
        latest_report_time=raw.get("latest_report_time"),
    )


def _serialize_flood_point(fp: FloodPoint) -> dict[str, Any]:
    data = asdict(fp)
    data.pop("distance_km", None)
    return data


def _deserialize_flood_point(raw: dict[str, Any]) -> FloodPoint:
    return FloodPoint(
        point_id=str(raw["point_id"]),
        name=str(raw["name"]),
        source=str(raw.get("source") or "tower"),
        address=str(raw.get("address") or ""),
        district=str(raw.get("district") or ""),
        latitude=float(raw["latitude"]),
        longitude=float(raw["longitude"]),
        water_level_cm=float(raw["water_level_cm"]),
        is_flooded=bool(raw["is_flooded"]),
        station_type_id=raw.get("station_type_id"),
    )


def _serialize_river_station(rs: RiverStation) -> dict[str, Any]:
    data = asdict(rs)
    data.pop("distance_km", None)
    return data


def _deserialize_river_station(raw: dict[str, Any]) -> RiverStation:
    return RiverStation(
        station_id=str(raw["station_id"]),
        code=str(raw.get("code") or ""),
        name=str(raw["name"]),
        area=str(raw.get("area") or ""),
        district=str(raw.get("district") or ""),
        address=str(raw.get("address") or ""),
        latitude=float(raw["latitude"]),
        longitude=float(raw["longitude"]),
        water_level_m=float(raw["water_level_m"]),
    )


@dataclass
class EndpointCache:
    """Last known good raw data per API endpoint."""

    rain_stations: list[RainStation] = field(default_factory=list)
    hourly_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    hourly_latest_time: str | None = None
    flood_towers: list[FloodPoint] = field(default_factory=list)
    flood_reports: list[FloodPoint] = field(default_factory=list)
    river_stations: list[RiverStation] = field(default_factory=list)
    synthesis: dict[str, Any] = field(default_factory=dict)

    has_stations: bool = False
    has_hourly: bool = False
    has_water_stations: bool = False
    has_flood_reports: bool = False
    has_synthesis: bool = False
    last_success_update: datetime | None = None

    @property
    def has_any_data(self) -> bool:
        """Return True if at least one successful dataset is cached."""
        return self.last_success_update is not None and (
            self.has_stations
            or self.has_hourly
            or self.has_water_stations
            or self.has_flood_reports
            or self.has_synthesis
        )

    def available_endpoint_names(self) -> list[str]:
        """List endpoint keys currently backed by cache."""
        names: list[str] = []
        if self.has_stations:
            names.append("stations")
        if self.has_hourly:
            names.append("hourly_report")
        if self.has_water_stations:
            names.append("water_stations")
        if self.has_flood_reports:
            names.append("flood_reports")
        if self.has_synthesis:
            names.append("synthesis_report")
        return names

    def build_snapshot(
        self, endpoint_errors: dict[str, str] | None = None
    ) -> DanangApiSnapshot:
        """Build a fresh DanangApiSnapshot from cached endpoint payloads."""
        rain_stations = apply_hourly_to_rain_stations(
            self.rain_stations, self.hourly_map
        )
        towers = [replace(fp) for fp in self.flood_towers]
        reports = [replace(fp) for fp in self.flood_reports]
        rivers = [replace(rs) for rs in self.river_stations]
        return DanangApiSnapshot(
            rain_stations=rain_stations,
            flood_points=[*towers, *reports],
            river_stations=rivers,
            synthesis=dict(self.synthesis),
            hourly_latest_time=self.hourly_latest_time,
            endpoint_errors=dict(endpoint_errors or {}),
            hourly_map={k: dict(v) for k, v in self.hourly_map.items()},
            flood_towers=towers,
            flood_reports=reports,
        )

    def _payload_without_timestamp(self) -> dict[str, Any]:
        return {
            "rain_stations": [_serialize_rain_station(s) for s in self.rain_stations],
            "hourly_map": self.hourly_map,
            "hourly_latest_time": self.hourly_latest_time,
            "flood_towers": [_serialize_flood_point(p) for p in self.flood_towers],
            "flood_reports": [_serialize_flood_point(p) for p in self.flood_reports],
            "river_stations": [
                _serialize_river_station(r) for r in self.river_stations
            ],
            "synthesis": self.synthesis,
            "has_stations": self.has_stations,
            "has_hourly": self.has_hourly,
            "has_water_stations": self.has_water_stations,
            "has_flood_reports": self.has_flood_reports,
            "has_synthesis": self.has_synthesis,
        }

    def data_signature(self) -> str:
        """Return a deterministic signature of cached measurements."""
        return json.dumps(
            self._payload_without_timestamp(), sort_keys=True, ensure_ascii=False
        )

    def to_storage_dict(self) -> dict[str, Any]:
        """Serialize cache state for Home Assistant Store."""
        payload = self._payload_without_timestamp()
        payload["last_success_update"] = (
            self.last_success_update.astimezone(timezone.utc).isoformat()
            if self.last_success_update
            else None
        )
        return payload

    @classmethod
    def from_storage_dict(cls, raw: dict[str, Any]) -> EndpointCache:
        """Deserialize cache state from Home Assistant Store."""
        if not isinstance(raw, dict):
            raise ValueError("Cache storage payload is not a dict")

        last_update = _parse_iso_utc(raw.get("last_success_update"))
        if last_update is None:
            raise ValueError("Cache storage payload missing valid last_success_update")

        rain_stations = [
            _deserialize_rain_station(item)
            for item in (raw.get("rain_stations") or [])
            if isinstance(item, dict)
        ]
        flood_towers = [
            _deserialize_flood_point(item)
            for item in (raw.get("flood_towers") or [])
            if isinstance(item, dict)
        ]
        flood_reports = [
            _deserialize_flood_point(item)
            for item in (raw.get("flood_reports") or [])
            if isinstance(item, dict)
        ]
        river_stations = [
            _deserialize_river_station(item)
            for item in (raw.get("river_stations") or [])
            if isinstance(item, dict)
        ]
        hourly_raw = raw.get("hourly_map")
        hourly_map = (
            {str(k): dict(v) for k, v in hourly_raw.items() if isinstance(v, dict)}
            if isinstance(hourly_raw, dict)
            else {}
        )
        synthesis_raw = raw.get("synthesis")
        synthesis = dict(synthesis_raw) if isinstance(synthesis_raw, dict) else {}

        return cls(
            rain_stations=rain_stations,
            hourly_map=hourly_map,
            hourly_latest_time=(
                str(raw["hourly_latest_time"])
                if raw.get("hourly_latest_time") is not None
                else None
            ),
            flood_towers=flood_towers,
            flood_reports=flood_reports,
            river_stations=river_stations,
            synthesis=synthesis,
            has_stations=bool(raw.get("has_stations", bool(rain_stations))),
            has_hourly=bool(raw.get("has_hourly", bool(hourly_map))),
            has_water_stations=bool(
                raw.get("has_water_stations", bool(flood_towers or river_stations))
            ),
            has_flood_reports=bool(
                raw.get("has_flood_reports", bool(flood_reports))
            ),
            has_synthesis=bool(raw.get("has_synthesis", bool(synthesis))),
            last_success_update=last_update,
        )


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

    # Outage fallback / cache diagnostics
    api_online: bool = True
    using_cached_data: bool = False
    cached_endpoints: list[str] = field(default_factory=list)
    consecutive_failures: int = 0
    cache_age_minutes: float = 0.0
    last_error: str | None = None


def process_snapshot(
    snapshot: DanangApiSnapshot,
    home_lat: float,
    home_lon: float,
    radius_km: float,
    station_count: int,
    now: datetime | None = None,
    *,
    api_online: bool = True,
    using_cached_data: bool = False,
    cached_endpoints: list[str] | None = None,
    consecutive_failures: int = 0,
    cache_age_minutes: float = 0.0,
    last_error: str | None = None,
) -> DanangRainData:
    """Filter and compute nearby rain, flood, and river metrics using Haversine."""
    # Rain stations within radius
    rain_in_radius: list[RainStation] = []
    for st in snapshot.rain_stations:
        dist = round(haversine_km(home_lat, home_lon, st.latitude, st.longitude), 2)
        if dist <= radius_km:
            rain_in_radius.append(replace(st, distance_km=dist))

    rain_in_radius.sort(
        key=lambda s: s.distance_km if s.distance_km is not None else 9999.0
    )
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
            flood_in_radius.append(replace(fp, distance_km=dist))

    flood_in_radius.sort(
        key=lambda p: p.distance_km if p.distance_km is not None else 9999.0
    )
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
            river_in_radius.append(replace(rs, distance_km=dist))

    river_in_radius.sort(
        key=lambda r: r.distance_km if r.distance_km is not None else 9999.0
    )
    nearest_river = river_in_radius[0] if river_in_radius else None

    cached_list = list(cached_endpoints or [])
    has_any_nearby = bool(selected_rain or flood_in_radius or river_in_radius)
    if not api_online and using_cached_data:
        status = "cached"
    elif cached_list:
        status = "partial_cached" if has_any_nearby else "error"
    elif snapshot.endpoint_errors:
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
        data_available=has_any_nearby,
        synthesis=snapshot.synthesis,
        endpoint_errors=snapshot.endpoint_errors,
        hourly_latest_time=snapshot.hourly_latest_time,
        api_online=api_online,
        using_cached_data=using_cached_data,
        cached_endpoints=cached_list,
        consecutive_failures=consecutive_failures,
        cache_age_minutes=cache_age_minutes,
        last_error=last_error,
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
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, _cache_storage_key(entry.entry_id)
        )
        self._cache = EndpointCache()
        self._consecutive_failures: int = 0
        self._last_error: str | None = None
        self._last_partial_error_key: str | None = None
        self._last_saved_signature: str | None = None
        self._last_saved_at: datetime | None = None
        self._dirty_cache: bool = False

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
            self._get_opt(
                CONF_FLOOD_WARNING_THRESHOLD, DEFAULT_FLOOD_WARNING_THRESHOLD_CM
            )
        )

    @property
    def river_warning_threshold(self) -> float:
        return float(
            self._get_opt(
                CONF_RIVER_WARNING_THRESHOLD, DEFAULT_RIVER_WARNING_THRESHOLD_M
            )
        )

    @property
    def monitor_mode(self) -> str:
        return str(self._get_opt(CONF_MONITOR_MODE, MODE_ALL))

    @property
    def has_cached_data(self) -> bool:
        """Return True if coordinator has a valid fallback cache."""
        return self._cache.has_any_data

    async def async_load_cache(self) -> bool:
        """Load last known good API snapshot from persistent HA storage."""
        try:
            raw = await self._store.async_load()
        except Exception as err:
            _LOGGER.warning("Không thể đọc cache Đà Nẵng Rain từ đĩa: %s", err)
            return False

        if not raw:
            return False

        try:
            loaded = EndpointCache.from_storage_dict(raw)
        except Exception as err:
            _LOGGER.warning("Cache Đà Nẵng Rain trên đĩa không hợp lệ, bỏ qua: %s", err)
            return False

        if not loaded.has_any_data:
            return False

        self._cache = loaded
        self._last_saved_signature = loaded.data_signature()
        self._last_saved_at = loaded.last_success_update
        self._dirty_cache = False
        _LOGGER.debug(
            "Đã nạp cache Đà Nẵng Rain từ đĩa (cập nhật lúc %s)",
            loaded.last_success_update,
        )
        return True

    async def async_save_cache(
        self, *, force: bool = False, now: datetime | None = None
    ) -> bool:
        """Persist cached snapshot to HA storage while minimizing unnecessary writes."""
        if not self._cache.has_any_data:
            return False

        current_time = now or datetime.now(timezone.utc)
        sig = self._cache.data_signature()
        elapsed = (
            (current_time - self._last_saved_at).total_seconds()
            if self._last_saved_at is not None
            else float("inf")
        )

        should_save = (
            (force and self._dirty_cache)
            or self._last_saved_signature is None
            or sig != self._last_saved_signature
            or elapsed >= CACHE_SAVE_MIN_INTERVAL_SEC
        )
        if not should_save:
            return False

        try:
            await self._store.async_save(self._cache.to_storage_dict())
        except Exception as err:
            _LOGGER.warning("Không thể lưu cache Đà Nẵng Rain xuống đĩa: %s", err)
            return False

        self._last_saved_signature = sig
        self._last_saved_at = current_time
        self._dirty_cache = False
        return True

    async def async_handle_shutdown(self, _event: Any = None) -> None:
        """Flush any unsaved timestamp updates when Home Assistant stops."""
        await self.async_save_cache(force=True)

    def _get_home_coordinates(self) -> tuple[float, float]:
        home_state = self.hass.states.get("zone.home")
        if (
            home_state
            and "latitude" in home_state.attributes
            and "longitude" in home_state.attributes
        ):
            return (
                float(home_state.attributes["latitude"]),
                float(home_state.attributes["longitude"]),
            )
        return float(self.hass.config.latitude), float(self.hass.config.longitude)

    def _calc_cache_age_minutes(self, now: datetime) -> float:
        if self._cache.last_success_update is None:
            return 0.0
        delta = (now - self._cache.last_success_update).total_seconds()
        return round(max(0.0, delta / 60.0), 1)

    def _build_full_cache_fallback(
        self,
        *,
        home_lat: float,
        home_lon: float,
        now: datetime,
        error_msg: str,
        endpoint_errors: dict[str, str],
    ) -> DanangRainData:
        """Return processed data from full cache when API is completely unavailable."""
        self._consecutive_failures += 1
        self._last_error = error_msg
        self._last_partial_error_key = None

        age_minutes = self._calc_cache_age_minutes(now)
        if (
            self._consecutive_failures == 1
            or self._consecutive_failures % OUTAGE_LOG_REMINDER_CYCLES == 0
        ):
            _LOGGER.warning(
                "API Đà Nẵng Rain đang gặp sự cố (lần lỗi liên tiếp #%d, giữ nguyên dữ liệu cũ cách đây %.1f phút): %s",
                self._consecutive_failures,
                age_minutes,
                error_msg,
            )
        else:
            _LOGGER.debug(
                "API Đà Nẵng Rain vẫn đang lỗi (#%d), tiếp tục giữ dữ liệu cũ: %s",
                self._consecutive_failures,
                error_msg,
            )

        cached_snapshot = self._cache.build_snapshot(endpoint_errors=endpoint_errors)
        return process_snapshot(
            snapshot=cached_snapshot,
            home_lat=home_lat,
            home_lon=home_lon,
            radius_km=self.radius_km,
            station_count=self.station_count,
            now=self._cache.last_success_update or now,
            api_online=False,
            using_cached_data=True,
            cached_endpoints=self._cache.available_endpoint_names(),
            consecutive_failures=self._consecutive_failures,
            cache_age_minutes=age_minutes,
            last_error=error_msg,
        )

    def _merge_with_cache(
        self, snapshot: DanangApiSnapshot
    ) -> tuple[DanangApiSnapshot, list[str], int, int]:
        """Merge fresh endpoint results with cached fallback for failed/degraded endpoints."""
        endpoint_errors = dict(snapshot.endpoint_errors)
        cached_endpoints: list[str] = []
        live_updated_count = 0
        live_measurement_count = 0

        # 1. Rain stations (/v1/stations) — treat empty list as degraded if cache has stations
        stations_ok = "stations" in snapshot.succeeded_endpoints
        if stations_ok and (snapshot.rain_stations or not self._cache.rain_stations):
            self._cache.rain_stations = [
                replace(
                    st,
                    rain_1h_mm=None,
                    rain_today_mm=None,
                    latest_report_time=None,
                    distance_km=None,
                )
                for st in snapshot.rain_stations
            ]
            self._cache.has_stations = True
            live_updated_count += 1
            live_measurement_count += 1
        else:
            if stations_ok and not snapshot.rain_stations and self._cache.rain_stations:
                endpoint_errors["stations"] = (
                    "API trả danh sách trạm mưa rỗng bất thường; giữ nguyên dữ liệu cũ"
                )
            if self._cache.has_stations:
                cached_endpoints.append("stations")

        # 2. Hourly rain report (detail_hourly_report) — treat empty map as degraded if cache has entries
        hourly_ok = "hourly_report" in snapshot.succeeded_endpoints
        if hourly_ok and (snapshot.hourly_map or not self._cache.hourly_map):
            self._cache.hourly_map = {
                k: dict(v) for k, v in snapshot.hourly_map.items()
            }
            self._cache.hourly_latest_time = snapshot.hourly_latest_time
            self._cache.has_hourly = True
            live_updated_count += 1
            live_measurement_count += 1
        else:
            if hourly_ok and not snapshot.hourly_map and self._cache.hourly_map:
                endpoint_errors["hourly_report"] = (
                    "API trả báo cáo mưa theo giờ rỗng bất thường; giữ nguyên dữ liệu cũ"
                )
            if self._cache.has_hourly:
                cached_endpoints.append("hourly_report")

        # 3. Water stations (flood towers + river gauges) — treat empty as degraded if cache has entries
        water_ok = "water_stations" in snapshot.succeeded_endpoints
        has_live_water = bool(snapshot.flood_towers or snapshot.river_stations)
        has_cached_water = bool(self._cache.flood_towers or self._cache.river_stations)
        if water_ok and (has_live_water or not has_cached_water):
            self._cache.flood_towers = [
                replace(fp, distance_km=None) for fp in snapshot.flood_towers
            ]
            self._cache.river_stations = [
                replace(rs, distance_km=None) for rs in snapshot.river_stations
            ]
            self._cache.has_water_stations = True
            live_updated_count += 1
            live_measurement_count += 1
        else:
            if water_ok and not has_live_water and has_cached_water:
                endpoint_errors["water_stations"] = (
                    "API trả danh sách trạm ngập/sông rỗng bất thường; giữ nguyên dữ liệu cũ"
                )
            if self._cache.has_water_stations:
                cached_endpoints.append("water_stations")

        # 4. Active flood reports (/v1/flood/reports) — empty list IS normal when not flooding
        if "flood_reports" in snapshot.succeeded_endpoints:
            self._cache.flood_reports = [
                replace(fp, distance_km=None) for fp in snapshot.flood_reports
            ]
            self._cache.has_flood_reports = True
            live_updated_count += 1
            live_measurement_count += 1
        elif self._cache.has_flood_reports:
            cached_endpoints.append("flood_reports")

        # 5. Synthesis report
        if "synthesis_report" in snapshot.succeeded_endpoints:
            self._cache.synthesis = dict(snapshot.synthesis)
            self._cache.has_synthesis = True
            live_updated_count += 1
        elif self._cache.has_synthesis:
            cached_endpoints.append("synthesis_report")

        merged = self._cache.build_snapshot(endpoint_errors=endpoint_errors)
        return merged, cached_endpoints, live_updated_count, live_measurement_count

    async def _async_update_data(self) -> DanangRainData:
        """Fetch latest data from muangap.danang.gov.vn and process near zone.home."""
        home_lat, home_lon = self._get_home_coordinates()
        now = datetime.now(timezone.utc)

        try:
            snapshot = await self.client.fetch_all_data()
        except DanangRainApiError as err:
            if self._cache.has_any_data:
                return self._build_full_cache_fallback(
                    home_lat=home_lat,
                    home_lon=home_lon,
                    now=now,
                    error_msg=str(err),
                    endpoint_errors={"all": str(err)},
                )
            raise UpdateFailed(f"Lỗi kết nối API Đà Nẵng Rain: {err}") from err

        (
            merged_snapshot,
            cached_endpoints,
            live_updated_count,
            live_measurement_count,
        ) = self._merge_with_cache(snapshot)

        # If no measurement endpoint succeeded (e.g., all failed/degraded, or only synthesis succeeded)
        if live_measurement_count == 0 and self._cache.has_any_data:
            err_summary = "; ".join(
                f"{k}: {v}" for k, v in merged_snapshot.endpoint_errors.items()
            ) or "All measurement endpoints failed or returned empty data"
            return self._build_full_cache_fallback(
                home_lat=home_lat,
                home_lon=home_lon,
                now=now,
                error_msg=err_summary,
                endpoint_errors=merged_snapshot.endpoint_errors,
            )

        if self._consecutive_failures > 0:
            _LOGGER.info(
                "Đã kết nối lại API Đà Nẵng Rain sau %d lần lỗi liên tiếp",
                self._consecutive_failures,
            )
            self._consecutive_failures = 0

        self._cache.last_success_update = now
        self._dirty_cache = True
        await self.async_save_cache(now=now)

        if merged_snapshot.endpoint_errors:
            err_summary = "; ".join(
                f"{k}: {v}" for k, v in merged_snapshot.endpoint_errors.items()
            )
            self._last_error = err_summary
            err_key = ",".join(sorted(merged_snapshot.endpoint_errors.keys()))
            if err_key != self._last_partial_error_key:
                _LOGGER.warning(
                    "Một số endpoint Đà Nẵng Rain gặp sự cố (%s), đang giữ dữ liệu cũ cho các phần lỗi",
                    err_key,
                )
                self._last_partial_error_key = err_key
        else:
            self._last_error = None
            self._last_partial_error_key = None

        return process_snapshot(
            snapshot=merged_snapshot,
            home_lat=home_lat,
            home_lon=home_lon,
            radius_km=self.radius_km,
            station_count=self.station_count,
            now=now,
            api_online=True,
            using_cached_data=bool(cached_endpoints),
            cached_endpoints=cached_endpoints,
            consecutive_failures=0,
            cache_age_minutes=0.0,
            last_error=self._last_error,
        )
