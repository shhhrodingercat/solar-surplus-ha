"""Config flow: credenziali Tuya, sorgenti di misura e file YAML facoltativo."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    API_REGIONS,
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    CONF_DRIVER,
    CONF_SOURCES,
    DEFAULT_DRIVER,
    DOMAIN,
)
from .core import WallboxConfig
from .drivers import DRIVERS, CannotConnect, InvalidAuth
from .yaml_config import SOURCE_KEYS, ConfigError, build_sources, load_yaml_config

_LOGGER = logging.getLogger(__name__)

SOURCE_DOMAINS = {
    "production": "sensor",
    "meter": "sensor",
    "sun": "sun",
    "car_battery": "sensor",
    "remaining_production": "sensor",
    "telework_calendar": "calendar",
}
REQUIRED_SOURCES = ("production", "meter")


def _resolve(hass: Any, value: str) -> str:
    from . import resolve_config_path

    return resolve_config_path(hass, value)


def _sources_schema(defaults: dict[str, Any]) -> vol.Schema:
    fields: dict[Any, Any] = {}
    for key in SOURCE_KEYS:
        selector = EntitySelector(EntitySelectorConfig(domain=SOURCE_DOMAINS[key]))
        value = defaults.get(key) or ("sun.sun" if key == "sun" else None)
        if key in REQUIRED_SOURCES:
            marker: Any = vol.Required(key, default=value) if value else vol.Required(key)
        else:
            marker = vol.Optional(key, description={"suggested_value": value})
        fields[marker] = selector
    fields[
        vol.Optional(
            CONF_CONFIG_PATH, description={"suggested_value": defaults.get(CONF_CONFIG_PATH, "")}
        )
    ] = str
    return vol.Schema(fields)


async def _validate_sources(hass: Any, user_input: dict[str, Any]) -> dict[str, str]:
    """Controlla le sorgenti e, se indicato, il file YAML facoltativo."""
    sources_raw = {key: user_input[key] for key in SOURCE_KEYS if user_input.get(key)}
    try:
        fallback = build_sources(sources_raw)
    except ConfigError as err:
        _LOGGER.warning("Sorgenti non valide: %s", err)
        return {"base": "invalid_sources"}
    path = (user_input.get(CONF_CONFIG_PATH) or "").strip()
    if path:
        try:
            await hass.async_add_executor_job(load_yaml_config, _resolve(hass, path), fallback)
        except ConfigError as err:
            _LOGGER.warning("Configurazione YAML non valida: %s", err)
            return {CONF_CONFIG_PATH: "invalid_config"}
    return {}


def _split(user_input: dict[str, Any]) -> tuple[dict[str, str], str]:
    sources = {key: user_input[key] for key in SOURCE_KEYS if user_input.get(key)}
    return sources, (user_input.get(CONF_CONFIG_PATH) or "").strip()


class SolarSurplusConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._credentials: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_DEVICE_ID])
            self._abort_if_unique_id_configured()
            errors = await self._validate_credentials(user_input)
            if not errors:
                self._credentials = user_input
                return await self.async_step_sources()

        current = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_API_REGION, default=current.get(CONF_API_REGION, "eu")
                ): SelectSelector(
                    SelectSelectorConfig(options=API_REGIONS, translation_key="region")
                ),
                vol.Required(CONF_API_KEY, default=current.get(CONF_API_KEY, "")): str,
                vol.Required(CONF_API_SECRET): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(CONF_DEVICE_ID, default=current.get(CONF_DEVICE_ID, "")): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_sources(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await _validate_sources(self.hass, user_input)
            if not errors:
                sources, path = _split(user_input)
                return self.async_create_entry(
                    title="Solar Surplus",
                    data={
                        **self._credentials,
                        CONF_DRIVER: DEFAULT_DRIVER,
                        CONF_SOURCES: sources,
                        CONF_CONFIG_PATH: path,
                    },
                )
        return self.async_show_form(
            step_id="sources", data_schema=_sources_schema(user_input or {}), errors=errors
        )

    async def _validate_credentials(self, data: dict[str, Any]) -> dict[str, str]:
        driver = DRIVERS[DEFAULT_DRIVER](
            self.hass,
            region=data[CONF_API_REGION],
            api_key=data[CONF_API_KEY],
            api_secret=data[CONF_API_SECRET],
            device_id=data[CONF_DEVICE_ID],
            wallbox_cfg=WallboxConfig,
        )
        try:
            await driver.async_read()
        except InvalidAuth:
            return {"base": "invalid_auth"}
        except CannotConnect as err:
            _LOGGER.warning("Wallbox non raggiungibile: %s", err)
            return {"base": "cannot_connect"}
        return {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> OptionsFlow:
        return SolarSurplusOptionsFlow()


class SolarSurplusOptionsFlow(OptionsFlow):
    """Cambia le sorgenti di misura e il file YAML facoltativo."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        data = self.config_entry.data
        if user_input is not None:
            errors = await _validate_sources(self.hass, user_input)
            if not errors:
                sources, path = _split(user_input)
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data={**data, CONF_SOURCES: sources, CONF_CONFIG_PATH: path},
                )
                return self.async_create_entry(data={})

        defaults = {
            **(data.get(CONF_SOURCES) or {}),
            CONF_CONFIG_PATH: data.get(CONF_CONFIG_PATH, ""),
        }
        return self.async_show_form(
            step_id="init", data_schema=_sources_schema(user_input or defaults), errors=errors
        )
