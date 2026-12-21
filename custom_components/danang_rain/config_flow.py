"""Config flow for Đà Nẵng Rain integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import DanangRainApiClient, DanangRainApiError
from .const import (
    CONF_FLOOD_WARNING_THRESHOLD,
    CONF_HEAVY_RAIN_THRESHOLD,
    CONF_MONITOR_MODE,
    CONF_NAME,
    CONF_RADIUS_KM,
    CONF_RIVER_WARNING_THRESHOLD,
    CONF_SCAN_INTERVAL,
    CONF_STATION_COUNT,
    DEFAULT_FLOOD_WARNING_THRESHOLD_CM,
    DEFAULT_HEAVY_RAIN_THRESHOLD_MM_H,
    DEFAULT_NAME,
    DEFAULT_RADIUS_KM,
    DEFAULT_RIVER_WARNING_THRESHOLD_M,
    DEFAULT_SCAN_INTERVAL_MIN,
    DEFAULT_STATION_COUNT,
    DOMAIN,
    MODE_ALL,
    MONITOR_MODES,
)


def _build_schema(defaults: dict[str, Any], include_name: bool = True) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if include_name:
        fields[vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME))] = str

    fields.update(
        {
            vol.Required(
                CONF_RADIUS_KM,
                default=defaults.get(CONF_RADIUS_KM, DEFAULT_RADIUS_KM),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=50,
                    step=0.5,
                    unit_of_measurement="km",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_STATION_COUNT,
                default=defaults.get(CONF_STATION_COUNT, DEFAULT_STATION_COUNT),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=10,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MIN),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=60,
                    step=1,
                    unit_of_measurement="phút",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_HEAVY_RAIN_THRESHOLD,
                default=defaults.get(
                    CONF_HEAVY_RAIN_THRESHOLD, DEFAULT_HEAVY_RAIN_THRESHOLD_MM_H
                ),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=200,
                    step=1,
                    unit_of_measurement="mm/h",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_FLOOD_WARNING_THRESHOLD,
                default=defaults.get(
                    CONF_FLOOD_WARNING_THRESHOLD, DEFAULT_FLOOD_WARNING_THRESHOLD_CM
                ),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=200,
                    step=1,
                    unit_of_measurement="cm",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_RIVER_WARNING_THRESHOLD,
                default=defaults.get(
                    CONF_RIVER_WARNING_THRESHOLD, DEFAULT_RIVER_WARNING_THRESHOLD_M
                ),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0.5,
                    max=20,
                    step=0.1,
                    unit_of_measurement="m",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MONITOR_MODE,
                default=defaults.get(CONF_MONITOR_MODE, MODE_ALL),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=MONITOR_MODES,
                    mode=SelectSelectorMode.DROPDOWN,
                    translation_key="monitor_mode",
                )
            ),
        }
    )
    return vol.Schema(fields)


class DanangRainConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Đà Nẵng Rain."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            session = async_get_clientsession(self.hass)
            client = DanangRainApiClient(session)
            try:
                await client.fetch_synthesis_report()
            except DanangRainApiError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME, DEFAULT_NAME),
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_build_schema({}, include_name=True),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DanangRainOptionsFlow:
        """Return the options flow handler."""
        return DanangRainOptionsFlow(config_entry)


class DanangRainOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for Đà Nẵng Rain."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self._config_entry.data, **self._config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_build_schema(current, include_name=False),
        )
