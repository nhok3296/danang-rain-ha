"""Unit tests for Haversine distance calculation."""

from __future__ import annotations

from custom_components.danang_rain.api import haversine_km


def test_haversine_zero_distance() -> None:
    """Distance to the same point must be 0."""
    assert haversine_km(16.005, 108.220, 16.005, 108.220) == 0.0


def test_haversine_hoa_xuan_station() -> None:
    """Verify distance from Hòa Xuân home area to Hòa Xuân rain station (~1.41 km)."""
    dist = haversine_km(16.005, 108.220, 15.995435, 108.211311)
    assert 1.35 <= dist <= 1.48


def test_haversine_known_city_pair() -> None:
    """Verify distance between Đà Nẵng and Hội An (~24-28 km)."""
    dist = haversine_km(16.0544, 108.2022, 15.8801, 108.3380)
    assert 23.0 <= dist <= 26.0
