"""Unit tests for coordinator snapshot processing."""

from __future__ import annotations

from custom_components.danang_rain.api import (
    DanangApiSnapshot,
    FloodPoint,
    RainStation,
    RiverStation,
)
from custom_components.danang_rain.coordinator import process_snapshot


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
