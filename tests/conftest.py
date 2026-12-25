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
    ha_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_uc = types.ModuleType("homeassistant.helpers.update_coordinator")

    class _Dummy:
        def __init__(self, *args, **kwargs):
            pass

        def __class_getitem__(cls, item):
            return cls

    class _DataUpdateCoordinator:
        def __init__(self, hass, logger, *, name, update_interval=None):
            self.hass = hass
            self.logger = logger
            self.name = name
            self.update_interval = update_interval
            self.data = None
            self.last_update_success = True
            self.last_exception = None

        def __class_getitem__(cls, item):
            return cls

    class _MemoryStore:
        """In-memory stub of homeassistant.helpers.storage.Store."""

        _shared_data: dict[str, object] = {}

        def __init__(self, hass, version, key):
            self.hass = hass
            self.version = version
            self.key = key

        async def async_load(self):
            return self._shared_data.get(self.key)

        async def async_save(self, data):
            self._shared_data[self.key] = data

        async def async_remove(self):
            self._shared_data.pop(self.key, None)

        def __class_getitem__(cls, item):
            return cls

    class _Platform:
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"

    ha_ce.ConfigEntry = _Dummy
    ha_const.Platform = _Platform
    ha_const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    ha_core.HomeAssistant = _Dummy
    ha_aio.async_get_clientsession = lambda hass: None
    ha_storage.Store = _MemoryStore
    ha_uc.DataUpdateCoordinator = _DataUpdateCoordinator
    ha_uc.UpdateFailed = Exception

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.config_entries"] = ha_ce
    sys.modules["homeassistant.const"] = ha_const
    sys.modules["homeassistant.core"] = ha_core
    sys.modules["homeassistant.helpers"] = ha_helpers
    sys.modules["homeassistant.helpers.aiohttp_client"] = ha_aio
    sys.modules["homeassistant.helpers.storage"] = ha_storage
    sys.modules["homeassistant.helpers.update_coordinator"] = ha_uc
