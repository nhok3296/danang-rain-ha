"""API client and data parser for muangap.danang.gov.vn."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
import logging
import math
from typing import Any

import aiohttp

from .const import (
    API_BASE_URL,
    DEFAULT_TIMEOUT_SEC,
    ENDPOINT_FLOOD_REPORTS,
    ENDPOINT_STATIONS,
    ENDPOINT_STATIONS_HOURLY,
    ENDPOINT_STATIONS_SYNTHESIS,
    ENDPOINT_WATER_STATIONS,
    FLOOD_TOWER_TYPE_IDS,
    MAX_RETRIES,
    MAX_STATION_PAGES,
    ORIGIN_URL,
    RAIN_INTENSITY_MAP,
    RETRY_BACKOFF_SEC,
    RIVER_LEVEL_TYPE_IDS,
)

_LOGGER = logging.getLogger(__name__)
VN_TZ = timezone(timedelta(hours=7))


class DanangRainApiError(Exception):
    """Base exception for Đà Nẵng Rain API errors."""


class DanangRainConnectionError(DanangRainApiError):
    """Raised when the API cannot be reached or times out."""


class DanangRainParseError(DanangRainApiError):
    """Raised when the API returns invalid or unexpected JSON."""


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance between two points in kilometers."""
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2.0 * radius_km * math.asin(math.sqrt(min(1.0, a)))


def _safe_float(val: Any) -> float | None:
    """Safely convert a value to float, returning None if invalid."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(num) or math.isinf(num):
        return None
    return num


def _normalize_name(name: str | None) -> str:
    """Normalize station name for cross-endpoint matching."""
    if not name:
        return ""
    return " ".join(name.strip().lower().split())


def _valid_coords(lat: float | None, lon: float | None) -> bool:
    """Validate geographic coordinates."""
    if lat is None or lon is None:
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and not (lat == 0.0 and lon == 0.0)


@dataclass
class RainStation:
    """Parsed rain station data."""

    station_id: str
    code: str
    name: str
    area: str
    district: str
    latitude: float
    longitude: float
    rain_10m_mm: float | None
    rain_24h_mm: float | None
    intensity_code: int
    intensity_label: str
    rain_1h_mm: float | None = None
    rain_today_mm: float | None = None
    latest_report_time: str | None = None
    distance_km: float | None = None


@dataclass
class FloodPoint:
    """Parsed flood monitoring point (automated tower or active report)."""

    point_id: str
    name: str
    source: str  # "tower" | "report"
    address: str
    district: str
    latitude: float
    longitude: float
    water_level_cm: float
    is_flooded: bool
    station_type_id: str | None = None
    distance_km: float | None = None


@dataclass
class RiverStation:
    """Parsed river water level station."""

    station_id: str
    code: str
    name: str
    area: str
    district: str
    address: str
    latitude: float
    longitude: float
    water_level_m: float
    distance_km: float | None = None


@dataclass
class DanangApiSnapshot:
    """Aggregated raw snapshot from all verified API endpoints."""

    rain_stations: list[RainStation] = field(default_factory=list)
    flood_points: list[FloodPoint] = field(default_factory=list)
    river_stations: list[RiverStation] = field(default_factory=list)
    synthesis: dict[str, Any] = field(default_factory=dict)
    hourly_latest_time: str | None = None
    endpoint_errors: dict[str, str] = field(default_factory=dict)
    hourly_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    flood_towers: list[FloodPoint] = field(default_factory=list)
    flood_reports: list[FloodPoint] = field(default_factory=list)
    succeeded_endpoints: set[str] = field(default_factory=set)


def apply_hourly_to_rain_stations(
    rain_stations: list[RainStation],
    hourly_map: dict[str, dict[str, Any]],
) -> list[RainStation]:
    """Return copies of rain stations enriched with hourly rainfall metrics."""
    merged: list[RainStation] = []
    for st in rain_stations:
        h_data = hourly_map.get(_normalize_name(st.name))
        if h_data:
            merged.append(
                replace(
                    st,
                    rain_1h_mm=h_data.get("rain_1h_mm"),
                    rain_today_mm=h_data.get("rain_today_mm"),
                    latest_report_time=h_data.get("latest_report_time"),
                )
            )
        else:
            merged.append(replace(st))
    return merged


class DanangRainApiClient:
    """Async HTTP client for muangap-api.danang.gov.vn."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout_sec)
        self._headers = {
            "Accept": "application/json",
            "Origin": ORIGIN_URL,
            "Referer": f"{ORIGIN_URL}/",
            "User-Agent": "HomeAssistant-DanangRain/1.0",
        }

    async def _get_json(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Perform GET request with retry and parse JSON."""
        url = f"{API_BASE_URL}{path}"
        last_err: Exception | None = None

        for attempt in range(MAX_RETRIES + 1):
            try:
                async with self._session.get(
                    url,
                    params=params,
                    headers=self._headers,
                    timeout=self._timeout,
                ) as resp:
                    if resp.status >= 500:
                        raise DanangRainConnectionError(
                            f"Server error {resp.status} from {path}"
                        )
                    if resp.status >= 400:
                        raise DanangRainApiError(
                            f"HTTP {resp.status} from {path}"
                        )
                    try:
                        return await resp.json(content_type=None)
                    except (ValueError, aiohttp.ContentTypeError) as err:
                        raise DanangRainParseError(
                            f"Invalid JSON from {path}: {err}"
                        ) from err
            except (TimeoutError, asyncio.TimeoutError, aiohttp.ClientError) as err:
                last_err = DanangRainConnectionError(
                    f"Connection error calling {path}: {err}"
                )
            except DanangRainConnectionError as err:
                last_err = err

            if attempt < MAX_RETRIES:
                await asyncio.sleep(RETRY_BACKOFF_SEC * (attempt + 1))

        assert last_err is not None
        raise last_err

    async def fetch_rain_stations(self) -> list[RainStation]:
        """Fetch all paginated rain stations from /v1/stations?page=0..N."""
        stations: list[RainStation] = []
        seen_ids: set[str] = set()
        total_expected: int | None = None

        for page in range(MAX_STATION_PAGES):
            payload = await self._get_json(ENDPOINT_STATIONS, params={"page": page})
            if not isinstance(payload, dict) or "data" not in payload:
                raise DanangRainParseError(
                    f"Unexpected /v1/stations payload on page {page}"
                )

            if total_expected is None and isinstance(payload.get("total"), int):
                total_expected = payload["total"]

            rows = payload.get("data")
            if not isinstance(rows, list):
                raise DanangRainParseError("/v1/stations 'data' is not a list")

            if not rows:
                break

            for row in rows:
                if not isinstance(row, dict):
                    continue
                station_id = str(row.get("id") or "")
                if not station_id or station_id in seen_ids:
                    continue
                seen_ids.add(station_id)

                coords = (row.get("location") or {}).get("coordinates")
                if not isinstance(coords, list) or len(coords) < 2:
                    continue
                lon = _safe_float(coords[0])
                lat = _safe_float(coords[1])
                if not _valid_coords(lat, lon):
                    continue

                intensity_raw = row.get("depth_intensity")
                intensity_code = int(intensity_raw) if isinstance(intensity_raw, (int, float)) else 0
                stations.append(
                    RainStation(
                        station_id=station_id,
                        code=str(row.get("code") or ""),
                        name=str(row.get("name") or station_id),
                        area=str(row.get("area") or ""),
                        district=str(row.get("district") or ""),
                        latitude=lat,  # type: ignore[arg-type]
                        longitude=lon,  # type: ignore[arg-type]
                        rain_10m_mm=_safe_float(row.get("depth")),
                        rain_24h_mm=_safe_float(row.get("total_depth_24_hours")),
                        intensity_code=intensity_code,
                        intensity_label=RAIN_INTENSITY_MAP.get(intensity_code, "Không xác định"),
                    )
                )

            if total_expected is not None and len(seen_ids) >= total_expected:
                break

        return stations

    async def fetch_hourly_rain_report(
        self,
        now: datetime | None = None,
    ) -> tuple[dict[str, dict[str, Any]], str | None]:
        """Fetch 1-hour and today's accumulated rainfall from detail_hourly_report."""
        payload = await self._get_json(ENDPOINT_STATIONS_HOURLY)
        if not isinstance(payload, dict) or "rainfallStations" not in payload:
            raise DanangRainParseError("Unexpected detail_hourly_report payload")

        key_times = payload.get("keyTimes") or []
        if not isinstance(key_times, list):
            key_times = []

        latest_time = str(key_times[-1]) if key_times else None
        today_str = (now or datetime.now(VN_TZ)).astimezone(VN_TZ).strftime("%d/%m/%Y")
        today_indices = [
            idx
            for idx, kt in enumerate(key_times)
            if isinstance(kt, str) and today_str in kt
        ]

        result: dict[str, dict[str, Any]] = {}
        for item in payload.get("rainfallStations") or []:
            if not isinstance(item, dict):
                continue
            norm_name = _normalize_name(item.get("name"))
            if not norm_name:
                continue
            rlist = item.get("rainfallList") or []
            if not isinstance(rlist, list):
                rlist = []

            rain_1h: float | None = None
            if rlist:
                rain_1h = _safe_float(rlist[-1])

            rain_today: float | None = None
            if today_indices and rlist:
                vals = [
                    _safe_float(rlist[idx])
                    for idx in today_indices
                    if idx < len(rlist)
                ]
                valid_vals = [v for v in vals if v is not None]
                if valid_vals:
                    rain_today = round(sum(valid_vals), 2)

            result[norm_name] = {
                "rain_1h_mm": round(rain_1h, 2) if rain_1h is not None else None,
                "rain_today_mm": rain_today,
                "latest_report_time": latest_time,
            }

        return result, latest_time

    async def fetch_water_stations(
        self,
    ) -> tuple[list[FloodPoint], list[RiverStation]]:
        """Fetch automated flood towers and river water level stations."""
        payload = await self._get_json(ENDPOINT_WATER_STATIONS)
        if not isinstance(payload, list):
            raise DanangRainParseError("Unexpected water_station/list_all payload")

        flood_towers: list[FloodPoint] = []
        river_stations: list[RiverStation] = []

        for row in payload:
            if not isinstance(row, dict):
                continue
            lat = _safe_float(row.get("latitude"))
            lon = _safe_float(row.get("longitude"))
            if not _valid_coords(lat, lon):
                continue

            type_id = str(row.get("waterStationTypeId") or "")
            depth_m = _safe_float(row.get("depth"))
            if depth_m is None:
                continue

            station_id = str(row.get("id") or "")
            name = str(row.get("name") or station_id)
            area = str(row.get("area") or "")
            district = str(row.get("district") or "")
            address = str(row.get("address") or "")

            if type_id in FLOOD_TOWER_TYPE_IDS:
                level_cm = max(0.0, round(depth_m * 100.0, 1))
                flood_towers.append(
                    FloodPoint(
                        point_id=station_id,
                        name=name,
                        source="tower",
                        address=address,
                        district=district,
                        latitude=lat,  # type: ignore[arg-type]
                        longitude=lon,  # type: ignore[arg-type]
                        water_level_cm=level_cm,
                        is_flooded=level_cm > 0.0,
                        station_type_id=type_id,
                    )
                )
            elif type_id in RIVER_LEVEL_TYPE_IDS:
                river_stations.append(
                    RiverStation(
                        station_id=station_id,
                        code=str(row.get("code") or ""),
                        name=name,
                        area=area,
                        district=district,
                        address=address,
                        latitude=lat,  # type: ignore[arg-type]
                        longitude=lon,  # type: ignore[arg-type]
                        water_level_m=round(depth_m, 2),
                    )
                )

        return flood_towers, river_stations

    async def fetch_active_flood_reports(self) -> list[FloodPoint]:
        """Fetch active flood reports from /v1/flood/reports."""
        payload = await self._get_json(ENDPOINT_FLOOD_REPORTS)
        if not isinstance(payload, dict) or "data" not in payload:
            raise DanangRainParseError("Unexpected /v1/flood/reports payload")

        rows = payload.get("data")
        if not isinstance(rows, list):
            raise DanangRainParseError("/v1/flood/reports 'data' is not a list")

        active_points: list[FloodPoint] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            # Only consider active flood reports (floodStatus == 1 and no end_time)
            if row.get("floodStatus") != 1:
                continue
            flood_time = row.get("flood_time") or {}
            if isinstance(flood_time, dict) and flood_time.get("end_time"):
                continue

            loc = row.get("location") or {}
            coords = loc.get("coordinates") if isinstance(loc, dict) else None
            if not isinstance(coords, list) or len(coords) < 2:
                continue
            lon = _safe_float(coords[0])
            lat = _safe_float(coords[1])
            if not _valid_coords(lat, lon):
                continue

            raw_level = _safe_float(row.get("water_level"))
            if raw_level is None:
                continue
            unit = str(row.get("flood_unit") or "cm").lower()
            level_cm = round(raw_level * 100.0, 1) if unit == "m" else round(raw_level, 1)
            level_cm = max(0.0, level_cm)

            address = str(loc.get("address") or "")
            district = str(loc.get("district_name") or "")
            point_id = str(row.get("_id") or "")
            active_points.append(
                FloodPoint(
                    point_id=point_id,
                    name=address or district or point_id,
                    source="report",
                    address=address,
                    district=district,
                    latitude=lat,  # type: ignore[arg-type]
                    longitude=lon,  # type: ignore[arg-type]
                    water_level_cm=level_cm,
                    is_flooded=level_cm > 0.0,
                )
            )

        return active_points

    async def fetch_synthesis_report(self) -> dict[str, Any]:
        """Fetch city-wide synthesis summary."""
        payload = await self._get_json(ENDPOINT_STATIONS_SYNTHESIS)
        if not isinstance(payload, dict):
            raise DanangRainParseError("Unexpected synthesis_report payload")
        return payload

    async def fetch_all_data(self) -> DanangApiSnapshot:
        """Fetch all endpoints concurrently and combine into a snapshot."""
        snapshot = DanangApiSnapshot()

        results = await asyncio.gather(
            self.fetch_rain_stations(),
            self.fetch_hourly_rain_report(),
            self.fetch_water_stations(),
            self.fetch_active_flood_reports(),
            self.fetch_synthesis_report(),
            return_exceptions=True,
        )

        stations_res, hourly_res, water_res, flood_res, synth_res = results

        # Check if all failed
        if all(isinstance(r, Exception) for r in results):
            raise DanangRainConnectionError(
                f"All API endpoints failed: {stations_res}"
            )

        hourly_map: dict[str, dict[str, Any]] = {}
        if isinstance(hourly_res, Exception):
            snapshot.endpoint_errors["hourly_report"] = str(hourly_res)
            _LOGGER.debug("Failed to fetch hourly rain report: %s", hourly_res)
        else:
            hourly_map, snapshot.hourly_latest_time = hourly_res
            snapshot.hourly_map = hourly_map
            snapshot.succeeded_endpoints.add("hourly_report")

        if isinstance(stations_res, Exception):
            snapshot.endpoint_errors["stations"] = str(stations_res)
            _LOGGER.debug("Failed to fetch rain stations: %s", stations_res)
        else:
            snapshot.succeeded_endpoints.add("stations")
            snapshot.rain_stations = apply_hourly_to_rain_stations(
                stations_res, hourly_map
            )

        if isinstance(water_res, Exception):
            snapshot.endpoint_errors["water_stations"] = str(water_res)
            _LOGGER.debug("Failed to fetch water stations: %s", water_res)
        else:
            towers, rivers = water_res
            snapshot.succeeded_endpoints.add("water_stations")
            snapshot.flood_towers = towers
            snapshot.flood_points.extend(towers)
            snapshot.river_stations.extend(rivers)

        if isinstance(flood_res, Exception):
            snapshot.endpoint_errors["flood_reports"] = str(flood_res)
            _LOGGER.debug("Failed to fetch flood reports: %s", flood_res)
        else:
            snapshot.succeeded_endpoints.add("flood_reports")
            snapshot.flood_reports = flood_res
            snapshot.flood_points.extend(flood_res)

        if isinstance(synth_res, Exception):
            snapshot.endpoint_errors["synthesis_report"] = str(synth_res)
            _LOGGER.debug("Failed to fetch synthesis report: %s", synth_res)
        else:
            snapshot.succeeded_endpoints.add("synthesis_report")
            snapshot.synthesis = synth_res

        return snapshot
