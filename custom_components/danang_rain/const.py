"""Constants for the Đà Nẵng Rain integration."""

from __future__ import annotations

DOMAIN = "danang_rain"
DEFAULT_NAME = "Đà Nẵng Rain"

API_BASE_URL = "https://muangap-api.danang.gov.vn"
ORIGIN_URL = "https://muangap.danang.gov.vn"

ENDPOINT_STATIONS = "/v1/stations"
ENDPOINT_STATIONS_HOURLY = "/v2/client/stations/detail_hourly_report"
ENDPOINT_STATIONS_SYNTHESIS = "/v2/client/stations/synthesis_report"
ENDPOINT_WATER_STATIONS = "/v2/client/water_station/list_all"
ENDPOINT_WATER_STATION_TYPES = "/v2/client/water_station/type"
ENDPOINT_FLOOD_REPORTS = "/v1/flood/reports"

# Verified waterStationTypeId values from /v2/client/water_station/type
WATER_TYPE_FLOOD_1M5 = "6699df2e5e72d8de60f4a15b"
WATER_TYPE_WATER_LEVEL = "6699df2e5e72d8de60f4a15e"
WATER_TYPE_FLOOD_3M = "6699df2e5e72d8de60f4a160"
WATER_TYPE_RESERVOIR = "676e251a3c3cce8b40faf69e"
WATER_TYPE_FLOODEYE = "6ae832d629a00dad2005c096"

FLOOD_TOWER_TYPE_IDS = {
    WATER_TYPE_FLOOD_1M5,
    WATER_TYPE_FLOOD_3M,
    WATER_TYPE_FLOODEYE,
}
RIVER_LEVEL_TYPE_IDS = {
    WATER_TYPE_WATER_LEVEL,
}

# Configuration keys
CONF_NAME = "name"
CONF_RADIUS_KM = "radius_km"
CONF_STATION_COUNT = "station_count"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_HEAVY_RAIN_THRESHOLD = "heavy_rain_threshold"
CONF_FLOOD_WARNING_THRESHOLD = "flood_warning_threshold"
CONF_RIVER_WARNING_THRESHOLD = "river_warning_threshold"
CONF_MONITOR_MODE = "monitor_mode"

# Monitor modes
MODE_ALL = "all"
MODE_RAIN_ONLY = "rain_only"
MODE_RAIN_AND_FLOOD = "rain_and_flood"

MONITOR_MODES = [MODE_ALL, MODE_RAIN_AND_FLOOD, MODE_RAIN_ONLY]

# Defaults
DEFAULT_RADIUS_KM = 5.0
DEFAULT_STATION_COUNT = 3
DEFAULT_SCAN_INTERVAL_MIN = 5
DEFAULT_HEAVY_RAIN_THRESHOLD_MM_H = 16.0
DEFAULT_FLOOD_WARNING_THRESHOLD_CM = 10.0
DEFAULT_RIVER_WARNING_THRESHOLD_M = 2.5

# HTTP / Retry settings
DEFAULT_TIMEOUT_SEC = 15
MAX_RETRIES = 2
RETRY_BACKOFF_SEC = 1.5
MAX_STATION_PAGES = 15

# Cache / Storage settings
STORAGE_VERSION = 1
CACHE_SAVE_MIN_INTERVAL_SEC = 1800  # 30 minutes when data unchanged
OUTAGE_LOG_REMINDER_CYCLES = 12  # ~1 hour at default 5-minute scan interval

# Rain intensity labels from muangap.danang.gov.vn
RAIN_INTENSITY_MAP = {
    0: "Không mưa",
    1: "Mưa nhỏ",
    2: "Mưa vừa",
    3: "Mưa to",
    4: "Mưa rất to",
}

ATTRIBUTION = "Dữ liệu từ Hệ thống theo dõi mưa ngập TP. Đà Nẵng (muangap.danang.gov.vn)"
