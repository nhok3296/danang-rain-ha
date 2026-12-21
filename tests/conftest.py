"""Pytest configuration and minimal Home Assistant stubs for standalone testing."""

from __future__ import annotations

import sys
import types
from pathlib import Path

# Add project root so `custom_components.danang_rain` is importable
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Provide lightweight stubs for homeassistant modules when HA is not installed
if "homeassistant" not in sys.modules:
    ha = types.ModuleType("homeassistant")
    ha_ce = types.ModuleType("homeassistant.config_entries")
    ha_const = types.ModuleType("homeassistant.const")
    ha_core = types.ModuleType("homeassistant.core")
    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_aio = types.ModuleType("homeassistant.helpers.aiohttp_client")
    ha_uc = types.ModuleType("homeassistant.helpers.update_coordinator")

    class _Dummy:
        def __init__(self, *args, **kwargs):
            pass

        def __class_getitem__(cls, item):
            return cls

    class _Platform:
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"

    ha_ce.ConfigEntry = _Dummy
    ha_const.Platform = _Platform
    ha_core.HomeAssistant = _Dummy
    ha_aio.async_get_clientsession = lambda hass: None
    ha_uc.DataUpdateCoordinator = _Dummy
    ha_uc.UpdateFailed = Exception

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.config_entries"] = ha_ce
    sys.modules["homeassistant.const"] = ha_const
    sys.modules["homeassistant.core"] = ha_core
    sys.modules["homeassistant.helpers"] = ha_helpers
    sys.modules["homeassistant.helpers.aiohttp_client"] = ha_aio
    sys.modules["homeassistant.helpers.update_coordinator"] = ha_uc
