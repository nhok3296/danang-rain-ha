"""Unit tests for coordinator snapshot processing and outage cache fallback."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.danang_rain.api import (
    DanangApiSnapshot,
    DanangRainConnectionError,
    FloodPoint,
    RainStation,
    RiverStation,
    apply_hourly_to_rain_stations,
)
from custom_components.danang_rain.coordinator import (
    DanangRainCoordinator,
    EndpointCache,
    process_snapshot,
)


def _make_hass(lat: float = 16.005, lon: float = 108.220) -> SimpleNamespace:
    zone_home = SimpleNamespace(attributes={"latitude": lat, "longitude": lon})
    states = SimpleNamespace(get=lambda entity_id: zone_home if entity_id == "zone.home" else None)
    config = SimpleNamespace(latitude=lat, longitude=lon)
    return SimpleNamespace(states=states, config=config)


def _make_entry(entry_id: str = "test_entry") -> SimpleNamespace:
    return SimpleNamespace(
        entry_id=entry_id,
        title="Đà Nẵng Rain",
        data={
            "radius_km": 5.0,
            "station_count": 3,
            "scan_interval": 5,
            "heavy_rain_threshold": 16.0,
            "flood_warning_threshold": 10.0,
            "river_warning_threshold": 2.5,
            "monitor_mode": "all",
        },
        options={},
    )


def _make_live_snapshot(
    *,
    rain_10m: float = 2.4,
    rain_1h: float = 8.5,
    rain_today: float = 14.2,
    rain_24h: float = 20.0,
    intensity_code: int = 2,
    intensity_label: str = "Mưa vừa",
    flood_tower_cm: float = 12.0,
    flood_report_cm: float | None = 25.0,
    river_m: float = 1.85,
) -> DanangApiSnapshot:
    rain_base = [
        RainStation(
            station_id="s1",
            code="101",
            name="Hòa Xuân",
            area="Hòa Xuân",
            district="Cẩm Lệ",
            latitude=15.995435,
            longitude=108.211311,
            rain_10m_mm=rain_10m,
            rain_24h_mm=rain_24h,
            intensity_code=intensity_code,
            intensity_label=intensity_label,
        )
    ]
    hourly_map = {
        "hòa xuân": {
            "rain_1h_mm": rain_1h,
            "rain_today_mm": rain_today,
            "latest_report_time": "10:00 25/12/2026",
        }
    }
    towers = [
        FloodPoint(
            point_id="t1",
            name="144 Nguyễn Xuân Hữu",
            source="tower",
            address="144 Nguyễn Xuân Hữu",
            district="Cẩm Lệ",
            latitude=16.01,
            longitude=108.20,
            water_level_cm=flood_tower_cm,
            is_flooded=flood_tower_cm > 0,
        )
    ]
    reports = (
        [
            FloodPoint(
                point_id="r1",
                name="Đường Lê Đại Hành",
                source="report",
                address="Lê Đại Hành",
                district="Cẩm Lệ",
                latitude=16.012,
                longitude=108.215,
                water_level_cm=flood_report_cm,
                is_flooded=flood_report_cm > 0,
            )
        ]
        if flood_report_cm is not None
        else []
    )
    rivers = [
        RiverStation(
            station_id="riv1",
            code="431002",
            name="Cầu Đỏ",
            area="Cẩm Lệ",
            district="Cẩm Lệ",
            address="",
            latitude=16.008,
            longitude=108.205,
            water_level_m=river_m,
        )
    ]
    return DanangApiSnapshot(
        rain_stations=apply_hourly_to_rain_stations(rain_base, hourly_map),
        flood_points=[*towers, *reports],
        river_stations=rivers,
        synthesis={"totalStations": 86},
        hourly_latest_time="10:00 25/12/2026",
        hourly_map=hourly_map,
        flood_towers=towers,
        flood_reports=reports,
        succeeded_endpoints={
            "stations",
            "hourly_report",
            "water_stations",
            "flood_reports",
            "synthesis_report",
        },
    )


def test_process_snapshot_no_stations_in_radius() -> None:
    """Ensure distant stations are never used when none exist in radius."""
    snapshot = DanangApiSnapshot(
        rain_stations=[
            RainStation(
                station_id="far1",
                code="999",
                name="Phước Thành",
                area="",
                district="",
                latitude=15.286044,
                longitude=107.891364,
                rain_10m_mm=12.0,
                rain_24h_mm=50.0,
                intensity_code=3,
                intensity_label="Mưa to",
                rain_1h_mm=20.0,
                rain_today_mm=30.0,
            )
        ],
        river_stations=[
            RiverStation(
                station_id="riv1",
                code="1",
                name="Cầu Trường Định",
                area="",
                district="",
                address="",
                latitude=16.107222,
                longitude=108.086944,
                water_level_m=2.0,
            )
        ],
    )

    data = process_snapshot(
        snapshot=snapshot,
        home_lat=16.005,
        home_lon=108.220,
        radius_km=5.0,
        station_count=3,
    )

    assert data.nearest_rain is None
    assert data.nearest_river is None
    assert data.nearby_rain_max_10m_mm is None
    assert data.data_status == "no_nearby_stations"
    assert data.data_available is False


def test_process_snapshot_selects_nearest_and_max() -> None:
    """Verify nearest station selection, station_count cap, and max calculation."""
    snapshot = DanangApiSnapshot(
        rain_stations=[
            RainStation(
                station_id="s1",
                code="1",
                name="Hòa Xuân",
                area="",
                district="",
                latitude=15.995435,
                longitude=108.211311,
                rain_10m_mm=1.2,
                rain_24h_mm=10.0,
                intensity_code=1,
                intensity_label="Mưa nhỏ",
                rain_1h_mm=5.0,
                rain_today_mm=8.0,
            ),
            RainStation(
                station_id="s2",
                code="2",
                name="Hòa Cường Nam",
                area="",
                district="",
                latitude=16.027778,
                longitude=108.220000,
                rain_10m_mm=4.4,
                rain_24h_mm=22.0,
                intensity_code=2,
                intensity_label="Mưa vừa",
                rain_1h_mm=14.0,
                rain_today_mm=19.0,
            ),
        ],
        flood_points=[
            FloodPoint(
                point_id="f1",
                name="144 Nguyễn Xuân Hữu",
                source="tower",
                address="",
                district="Cẩm Lệ",
                latitude=16.01,
                longitude=108.20,
                water_level_cm=12.0,
                is_flooded=True,
            )
        ],
    )

    data = process_snapshot(
        snapshot=snapshot,
        home_lat=16.005,
        home_lon=108.220,
        radius_km=5.0,
        station_count=3,
    )

    assert data.data_status == "ok"
    assert data.nearest_rain is not None
    assert data.nearest_rain.name == "Hòa Xuân"
    assert data.nearby_rain_max_10m_mm == 4.4
    assert data.nearby_rain_max_1h_mm == 14.0
    assert data.nearby_rain_max_today_mm == 19.0
    assert data.nearby_rain_max_24h_mm == 22.0
    assert data.nearby_flood_active_count == 1
    assert data.nearby_flood_max_cm == 12.0


def test_full_outage_retains_old_values_and_recovers() -> None:
    """When all API endpoints fail after a good fetch, retain old values and recover cleanly."""
    Store._shared_data.clear()
    coordinator = DanangRainCoordinator(_make_hass(), _make_entry("entry_outage"))
    live_snap = _make_live_snapshot()

    coordinator.client.fetch_all_data = AsyncMock(return_value=live_snap)
    first = asyncio.run(coordinator._async_update_data())

    assert first.data_status == "ok"
    assert first.api_online is True
    assert first.using_cached_data is False
    assert first.nearest_rain is not None
    assert first.nearest_rain.rain_10m_mm == 2.4
    assert first.nearest_rain.rain_1h_mm == 8.5
    assert first.nearest_rain.rain_today_mm == 14.2
    assert first.nearest_rain.intensity_label == "Mưa vừa"
    assert first.nearby_flood_max_cm == 25.0
    assert first.nearest_river is not None
    assert first.nearest_river.water_level_m == 1.85
    first_update_ts = first.last_update

    # Simulate total website outage
    coordinator.client.fetch_all_data = AsyncMock(
        side_effect=DanangRainConnectionError("Server error 502")
    )
    outage_1 = asyncio.run(coordinator._async_update_data())

    assert outage_1.data_status == "cached"
    assert outage_1.api_online is False
    assert outage_1.using_cached_data is True
    assert outage_1.consecutive_failures == 1
    assert outage_1.last_update == first_update_ts
    assert outage_1.nearest_rain is not None
    assert outage_1.nearest_rain.rain_10m_mm == 2.4
    assert outage_1.nearest_rain.rain_1h_mm == 8.5
    assert outage_1.nearest_rain.rain_today_mm == 14.2
    assert outage_1.nearest_rain.intensity_label == "Mưa vừa"
    assert outage_1.nearby_flood_max_cm == 25.0
    assert outage_1.nearest_river is not None
    assert outage_1.nearest_river.water_level_m == 1.85

    # Second consecutive outage increments failure counter
    outage_2 = asyncio.run(coordinator._async_update_data())
    assert outage_2.consecutive_failures == 2
    assert outage_2.api_online is False
    assert outage_2.last_update == first_update_ts

    # Website recovers with updated values
    recovered_snap = _make_live_snapshot(
        rain_10m=0.0,
        rain_1h=1.0,
        rain_today=15.2,
        intensity_code=0,
        intensity_label="Không mưa",
        flood_tower_cm=0.0,
        flood_report_cm=None,
        river_m=1.40,
    )
    coordinator.client.fetch_all_data = AsyncMock(return_value=recovered_snap)
    recovered = asyncio.run(coordinator._async_update_data())

    assert recovered.data_status == "ok"
    assert recovered.api_online is True
    assert recovered.using_cached_data is False
    assert recovered.consecutive_failures == 0
    assert recovered.last_error is None
    assert recovered.nearest_rain is not None
    assert recovered.nearest_rain.rain_10m_mm == 0.0
    assert recovered.nearest_rain.intensity_label == "Không mưa"
    assert recovered.nearby_flood_max_cm == 0.0
    assert recovered.nearby_flood_active_count == 0
    assert recovered.nearest_river is not None
    assert recovered.nearest_river.water_level_m == 1.40


def test_first_fetch_outage_without_cache_raises_update_failed() -> None:
    """Fresh install with no cache must still raise UpdateFailed when API is down."""
    Store._shared_data.clear()
    coordinator = DanangRainCoordinator(_make_hass(), _make_entry("entry_fresh"))
    coordinator.client.fetch_all_data = AsyncMock(
        side_effect=DanangRainConnectionError("Timeout")
    )

    with pytest.raises(UpdateFailed):
        asyncio.run(coordinator._async_update_data())


def test_partial_endpoint_failure_merges_with_cached_endpoints() -> None:
    """When only some endpoints fail, keep cached data for failed parts and update healthy parts."""
    Store._shared_data.clear()
    coordinator = DanangRainCoordinator(_make_hass(), _make_entry("entry_partial"))

    # Initial full healthy fetch
    coordinator.client.fetch_all_data = AsyncMock(return_value=_make_live_snapshot())
    asyncio.run(coordinator._async_update_data())

    # Case A: /v1/stations and /v2/client/water_station/list_all fail, hourly succeeds with new values
    partial_snap_a = DanangApiSnapshot(
        hourly_map={
            "hòa xuân": {
                "rain_1h_mm": 12.5,
                "rain_today_mm": 18.2,
                "latest_report_time": "11:00 25/12/2026",
            }
        },
        hourly_latest_time="11:00 25/12/2026",
        synthesis={"totalStations": 86},
        endpoint_errors={
            "stations": "502 Bad Gateway",
            "water_stations": "Timeout",
            "flood_reports": "Timeout",
        },
        succeeded_endpoints={"hourly_report", "synthesis_report"},
    )
    coordinator.client.fetch_all_data = AsyncMock(return_value=partial_snap_a)
    res_a = asyncio.run(coordinator._async_update_data())

    assert res_a.data_status == "partial_cached"
    assert res_a.api_online is True
    assert res_a.using_cached_data is True
    assert set(res_a.cached_endpoints) == {
        "stations",
        "water_stations",
        "flood_reports",
    }
    # Rain station retained from cache AND enriched with fresh hourly report!
    assert res_a.nearest_rain is not None
    assert res_a.nearest_rain.rain_10m_mm == 2.4
    assert res_a.nearest_rain.rain_1h_mm == 12.5
    assert res_a.nearest_rain.rain_today_mm == 18.2
    # Flood and river retained from cache!
    assert res_a.nearby_flood_max_cm == 25.0
    assert res_a.nearest_river is not None
    assert res_a.nearest_river.water_level_m == 1.85

    # Case B: hourly_report fails, stations succeeds with new 10m rain -> old hourly retained!
    fresh_stations = [
        RainStation(
            station_id="s1",
            code="101",
            name="Hòa Xuân",
            area="Hòa Xuân",
            district="Cẩm Lệ",
            latitude=15.995435,
            longitude=108.211311,
            rain_10m_mm=5.6,
            rain_24h_mm=24.0,
            intensity_code=3,
            intensity_label="Mưa to",
        )
    ]
    partial_snap_b = DanangApiSnapshot(
        rain_stations=fresh_stations,
        endpoint_errors={"hourly_report": "503 Service Unavailable"},
        succeeded_endpoints={"stations", "synthesis_report"},
        synthesis={"totalStations": 86},
    )
    coordinator.client.fetch_all_data = AsyncMock(return_value=partial_snap_b)
    res_b = asyncio.run(coordinator._async_update_data())

    assert res_b.data_status == "partial_cached"
    assert res_b.nearest_rain is not None
    assert res_b.nearest_rain.rain_10m_mm == 5.6
    assert res_b.nearest_rain.intensity_label == "Mưa to"
    assert res_b.nearest_rain.rain_1h_mm == 12.5
    assert res_b.nearest_rain.rain_today_mm == 18.2


def test_degraded_empty_station_payload_keeps_cache_while_empty_flood_reports_clears() -> None:
    """Empty /v1/stations or water_stations when cache is populated should keep cache; empty flood_reports is valid."""
    Store._shared_data.clear()
    coordinator = DanangRainCoordinator(_make_hass(), _make_entry("entry_degraded"))

    coordinator.client.fetch_all_data = AsyncMock(return_value=_make_live_snapshot())
    asyncio.run(coordinator._async_update_data())

    degraded_snap = DanangApiSnapshot(
        rain_stations=[],
        hourly_map={},
        flood_towers=[],
        flood_reports=[],
        river_stations=[],
        synthesis={"totalStations": 86},
        succeeded_endpoints={
            "stations",
            "hourly_report",
            "water_stations",
            "flood_reports",
            "synthesis_report",
        },
    )
    coordinator.client.fetch_all_data = AsyncMock(return_value=degraded_snap)
    res = asyncio.run(coordinator._async_update_data())

    assert res.data_status == "partial_cached"
    assert "stations" in res.cached_endpoints
    assert "hourly_report" in res.cached_endpoints
    assert "water_stations" in res.cached_endpoints
    assert "flood_reports" not in res.cached_endpoints
    # Rain & river & tower kept from cache
    assert res.nearest_rain is not None
    assert res.nearest_rain.rain_10m_mm == 2.4
    assert res.nearest_river is not None
    assert res.nearest_river.water_level_m == 1.85
    # Active citizen flood report (25 cm) cleared, leaving tower (12 cm)
    assert res.nearby_flood_max_cm == 12.0


def test_persistent_storage_survives_restart_during_outage() -> None:
    """After saving cache, a new coordinator instance loads disk cache if HA restarts during an outage."""
    Store._shared_data.clear()
    entry = _make_entry("entry_restart")

    coord_1 = DanangRainCoordinator(_make_hass(), entry)
    coord_1.client.fetch_all_data = AsyncMock(return_value=_make_live_snapshot())
    first = asyncio.run(coord_1._async_update_data())
    assert coord_1.has_cached_data is True

    # Simulate HA restart: brand-new coordinator instance, API is down on first refresh
    coord_2 = DanangRainCoordinator(_make_hass(), entry)
    assert asyncio.run(coord_2.async_load_cache()) is True

    coord_2.client.fetch_all_data = AsyncMock(
        side_effect=DanangRainConnectionError("DNS resolution failed")
    )
    restored = asyncio.run(coord_2._async_update_data())

    assert restored.data_status == "cached"
    assert restored.api_online is False
    assert restored.using_cached_data is True
    assert restored.last_update == first.last_update
    assert restored.nearest_rain is not None
    assert restored.nearest_rain.name == "Hòa Xuân"
    assert restored.nearest_rain.rain_10m_mm == 2.4
    assert restored.nearest_rain.rain_1h_mm == 8.5
    assert restored.nearest_rain.rain_today_mm == 14.2
    assert restored.nearby_flood_max_cm == 25.0
    assert restored.nearest_river is not None
    assert restored.nearest_river.water_level_m == 1.85


def test_corrupted_disk_cache_is_ignored_safely() -> None:
    """Corrupted cache payload on disk must never crash startup."""
    Store._shared_data.clear()
    entry = _make_entry("entry_corrupt")
    Store._shared_data["danang_rain.entry_corrupt"] = {"broken": True}

    coord = DanangRainCoordinator(_make_hass(), entry)
    assert asyncio.run(coord.async_load_cache()) is False
    assert coord.has_cached_data is False


def test_cache_save_throttling_and_force_flush() -> None:
    """Disk writes are skipped when unchanged within interval, but happen on change or force."""
    Store._shared_data.clear()
    coord = DanangRainCoordinator(_make_hass(), _make_entry("entry_throttle"))
    save_spy = AsyncMock(wraps=coord._store.async_save)
    coord._store.async_save = save_spy

    t0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
    coord._cache = EndpointCache(
        rain_stations=_make_live_snapshot().rain_stations,
        has_stations=True,
        last_success_update=t0,
    )
    coord._dirty_cache = True
    assert asyncio.run(coord.async_save_cache(now=t0)) is True
    assert save_spy.call_count == 1

    # Unchanged data 5 minutes later -> no disk write
    coord._dirty_cache = True
    assert asyncio.run(coord.async_save_cache(now=t0 + timedelta(minutes=5))) is False
    assert save_spy.call_count == 1

    # Force flush (e.g. on HA shutdown) -> writes to disk
    assert (
        asyncio.run(coord.async_save_cache(force=True, now=t0 + timedelta(minutes=5)))
        is True
    )
    assert save_spy.call_count == 2


def test_only_synthesis_succeeds_treated_as_cached_outage() -> None:
    """If all 4 measurement endpoints fail and only synthesis responds, keep old timestamp and mark cached."""
    Store._shared_data.clear()
    coord = DanangRainCoordinator(_make_hass(), _make_entry("entry_synth_only"))
    coord.client.fetch_all_data = AsyncMock(return_value=_make_live_snapshot())
    first = asyncio.run(coord._async_update_data())

    synth_only = DanangApiSnapshot(
        synthesis={"totalStations": 86},
        endpoint_errors={
            "stations": "502",
            "hourly_report": "502",
            "water_stations": "502",
            "flood_reports": "502",
        },
        succeeded_endpoints={"synthesis_report"},
    )
    coord.client.fetch_all_data = AsyncMock(return_value=synth_only)
    res = asyncio.run(coord._async_update_data())

    assert res.data_status == "cached"
    assert res.api_online is False
    assert res.using_cached_data is True
    assert res.consecutive_failures == 1
    assert res.last_update == first.last_update
    assert res.nearest_rain is not None
    assert res.nearest_rain.rain_10m_mm == 2.4

