"""Unit tests for DanangRainApiClient and JSON parsers."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.danang_rain.api import (
    DanangRainApiClient,
    DanangRainConnectionError,
    DanangRainParseError,
)
from custom_components.danang_rain.const import (
    WATER_TYPE_FLOOD_1M5,
    WATER_TYPE_WATER_LEVEL,
)

VN_TZ = timezone(timedelta(hours=7))


def _make_response(status: int = 200, json_data: Any = None, json_exc: Exception | None = None):
    resp = MagicMock()
    resp.status = status
    if json_exc is not None:
        resp.json = AsyncMock(side_effect=json_exc)
    else:
        resp.json = AsyncMock(return_value=json_data)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=resp)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


def test_fetch_rain_stations_pagination_and_missing_coords() -> None:
    """Test multi-page fetching and filtering out stations without valid coordinates."""
    page0 = {
        "status": "success",
        "total": 3,
        "data": [
            {
                "id": "s1",
                "code": "101",
                "name": "Hòa Xuân",
                "area": "Hòa Xuân",
                "district": "Cẩm Lệ",
                "location": {"coordinates": [108.211311, 15.995435]},
                "depth": 2.4,
                "total_depth_24_hours": 18.6,
                "depth_intensity": 2,
            },
            {
                "id": "s_bad",
                "code": "102",
                "name": "No Coords",
                "location": {"coordinates": []},
                "depth": 0,
                "total_depth_24_hours": 0,
            },
        ],
    }
    page1 = {
        "status": "success",
        "total": 3,
        "data": [
            {
                "id": "s2",
                "code": "103",
                "name": "Hòa Quý",
                "area": "Hòa Quý",
                "district": "Ngũ Hành Sơn",
                "location": {"coordinates": [108.240833, 15.985556]},
                "depth": None,
                "total_depth_24_hours": 5.0,
                "depth_intensity": 1,
            }
        ],
    }

    session = MagicMock(spec=aiohttp.ClientSession)
    session.get = MagicMock(side_effect=[_make_response(200, page0), _make_response(200, page1)])

    client = DanangRainApiClient(session)
    stations = asyncio.run(client.fetch_rain_stations())

    assert len(stations) == 2
    assert stations[0].name == "Hòa Xuân"
    assert stations[0].rain_10m_mm == 2.4
    assert stations[0].rain_24h_mm == 18.6
    assert stations[1].name == "Hòa Quý"
    assert stations[1].rain_10m_mm is None


def test_fetch_hourly_rain_report_intervals() -> None:
    """Test distinguishing 1h rainfall vs today's accumulated rainfall."""
    payload = {
        "total": 1,
        "keyTimes": [
            "23:00 20/12/2026",
            "00:00 21/12/2026",
            "01:00 21/12/2026",
            "02:00 21/12/2026",
        ],
        "rainfallStations": [
            {
                "name": "Hòa Xuân",
                "district": "Cẩm Lệ",
                "rainfallList": [10.0, 1.2, 2.3, 4.5],
            }
        ],
    }
    session = MagicMock(spec=aiohttp.ClientSession)
    session.get = MagicMock(return_value=_make_response(200, payload))

    client = DanangRainApiClient(session)
    now = datetime(2026, 12, 21, 2, 15, tzinfo=VN_TZ)
    hourly_map, latest = asyncio.run(client.fetch_hourly_rain_report(now=now))

    assert latest == "02:00 21/12/2026"
    assert hourly_map["hòa xuân"]["rain_1h_mm"] == 4.5
    assert hourly_map["hòa xuân"]["rain_today_mm"] == 8.0


def test_fetch_water_and_flood_reports() -> None:
    """Test separating flood towers from river stations and filtering active flood reports."""
    ws_payload = [
        {
            "id": "w1",
            "name": "144 Nguyễn Xuân Hữu",
            "waterStationTypeId": WATER_TYPE_FLOOD_1M5,
            "latitude": 16.01,
            "longitude": 108.20,
            "depth": 0.15,
        },
        {
            "id": "r1",
            "code": "431002",
            "name": "Cầu Trường Định",
            "waterStationTypeId": WATER_TYPE_WATER_LEVEL,
            "latitude": 16.107222,
            "longitude": 108.086944,
            "depth": 1.85,
        },
    ]
    flood_payload = {
        "status": "success",
        "data": [
            {
                "_id": "f_active",
                "floodStatus": 1,
                "flood_time": {"start_time": 1785838483, "end_time": None},
                "water_level": 25,
                "flood_unit": "cm",
                "location": {"coordinates": [108.22, 16.00], "address": "Đường X"},
            },
            {
                "_id": "f_ended",
                "floodStatus": 1,
                "flood_time": {"start_time": 1785838483, "end_time": 1785840000},
                "water_level": 40,
                "flood_unit": "cm",
                "location": {"coordinates": [108.22, 16.00], "address": "Đường Y"},
            },
        ],
    }

    session = MagicMock(spec=aiohttp.ClientSession)
    session.get = MagicMock(
        side_effect=[_make_response(200, ws_payload), _make_response(200, flood_payload)]
    )
    client = DanangRainApiClient(session)

    towers, rivers = asyncio.run(client.fetch_water_stations())
    reports = asyncio.run(client.fetch_active_flood_reports())

    assert len(towers) == 1
    assert towers[0].water_level_cm == 15.0
    assert towers[0].is_flooded is True
    assert len(rivers) == 1
    assert rivers[0].water_level_m == 1.85
    assert len(reports) == 1
    assert reports[0].point_id == "f_active"
    assert reports[0].water_level_cm == 25.0


def test_empty_and_invalid_json_and_timeout() -> None:
    """Test empty response, invalid JSON, and timeout handling."""
    # Empty stations
    session_empty = MagicMock(spec=aiohttp.ClientSession)
    session_empty.get = MagicMock(
        return_value=_make_response(200, {"status": "success", "total": 0, "data": []})
    )
    assert asyncio.run(DanangRainApiClient(session_empty).fetch_rain_stations()) == []

    # Invalid JSON
    session_bad = MagicMock(spec=aiohttp.ClientSession)
    session_bad.get = MagicMock(
        return_value=_make_response(200, json_exc=ValueError("bad json"))
    )
    with pytest.raises(DanangRainParseError):
        asyncio.run(DanangRainApiClient(session_bad).fetch_synthesis_report())

    # Timeout with retry exhaustion
    session_timeout = MagicMock(spec=aiohttp.ClientSession)
    session_timeout.get = MagicMock(side_effect=asyncio.TimeoutError())
    with pytest.raises(DanangRainConnectionError):
        asyncio.run(DanangRainApiClient(session_timeout).fetch_synthesis_report())


def test_connection_recovery() -> None:
    """Test that after a connection failure, the next fetch recovers cleanly."""
    session = MagicMock(spec=aiohttp.ClientSession)
    session.get = MagicMock(
        side_effect=[
            asyncio.TimeoutError(),
            asyncio.TimeoutError(),
            asyncio.TimeoutError(),
            _make_response(200, {"totalStations": 86}),
        ]
    )
    client = DanangRainApiClient(session)
    with pytest.raises(DanangRainConnectionError):
        asyncio.run(client.fetch_synthesis_report())

    recovered = asyncio.run(client.fetch_synthesis_report())
    assert recovered["totalStations"] == 86
