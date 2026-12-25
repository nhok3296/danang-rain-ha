"""Diagnostics support for Đà Nẵng Rain."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import DanangRainCoordinator

TO_REDACT = {"home_lat", "home_lon", "latitude", "longitude"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator: DanangRainCoordinator = hass.data[DOMAIN][entry.entry_id]
    data_dict = asdict(coordinator.data) if coordinator.data else {}

    return {
        "entry": {
            "title": entry.title,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "last_update_success": coordinator.last_update_success,
        "has_cached_data": coordinator.has_cached_data,
        "last_exception": str(coordinator.last_exception)
        if coordinator.last_exception
        else None,
        "data": async_redact_data(data_dict, TO_REDACT),
    }
