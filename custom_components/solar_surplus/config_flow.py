"""Config flow: credenziali Tuya e percorso del file YAML di configurazione."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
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
    DEFAULT_CONFIG_PATH,
    DEFAULT_DRIVER,
    DOMAIN,
)
from .core import WallboxConfig
from .drivers import DRIVERS, CannotConnect, InvalidAuth
from .yaml_config import ConfigError, load_yaml_config

_LOGGER = logging.getLogger(__name__)


def _resolve(hass: Any, value: str) -> str:
    from . import resolve_config_path

    return resolve_config_path(hass, value)


class SolarSurplusConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_DEVICE_ID])
            self._abort_if_unique_id_configured()
            errors = await self._validate(user_input)
            if not errors:
                return self.async_create_entry(
                    title="Solar Surplus", data={**user_input, CONF_DRIVER: DEFAULT_DRIVER}
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_API_REGION, default=(user_input or {}).get(CONF_API_REGION, "eu")
                ): SelectSelector(
                    SelectSelectorConfig(options=API_REGIONS, translation_key="region")
                ),
                vol.Required(CONF_API_KEY, default=(user_input or {}).get(CONF_API_KEY, "")): str,
                vol.Required(CONF_API_SECRET): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Required(
                    CONF_DEVICE_ID, default=(user_input or {}).get(CONF_DEVICE_ID, "")
                ): str,
                vol.Required(
                    CONF_CONFIG_PATH,
                    default=(user_input or {}).get(CONF_CONFIG_PATH, DEFAULT_CONFIG_PATH),
                ): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def _validate(self, data: dict[str, Any]) -> dict[str, str]:
        path = _resolve(self.hass, data[CONF_CONFIG_PATH])
        try:
            await self.hass.async_add_executor_job(load_yaml_config, path)
        except ConfigError as err:
            _LOGGER.warning("Configurazione YAML non valida: %s", err)
            return {CONF_CONFIG_PATH: "invalid_config"}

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
    """Permette di cambiare il file YAML senza rifare la configurazione."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            path = _resolve(self.hass, user_input[CONF_CONFIG_PATH])
            try:
                await self.hass.async_add_executor_job(load_yaml_config, path)
            except ConfigError as err:
                _LOGGER.warning("Configurazione YAML non valida: %s", err)
                errors[CONF_CONFIG_PATH] = "invalid_config"
            else:
                self.hass.config_entries.async_update_entry(
                    self.config_entry, data={**self.config_entry.data, **user_input}
                )
                return self.async_create_entry(data={})

        current = self.config_entry.data.get(CONF_CONFIG_PATH, DEFAULT_CONFIG_PATH)
        schema = vol.Schema({vol.Required(CONF_CONFIG_PATH, default=current): str})
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
