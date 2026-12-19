"""Solar Surplus: ricarica dell'auto e degli elettrodomestici col surplus solare."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady

from .const import (
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    CONF_DRIVER,
    CONF_LOCAL_HOST,
    CONF_LOCAL_KEY,
    CONF_LOCAL_VERSION,
    CONF_SOURCES,
    DEFAULT_DRIVER,
)
from .drivers import DRIVERS, CannotConnect, InvalidAuth
from .manager import SolarSurplusManager
from .yaml_config import ConfigError, build_sources, load_yaml_config

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DATE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]

type SolarSurplusConfigEntry = ConfigEntry[SolarSurplusManager]


def resolve_config_path(hass: HomeAssistant, value: str) -> str:
    path = Path(value)
    return str(path if path.is_absolute() else Path(hass.config.path(value)))


async def async_setup_entry(hass: HomeAssistant, entry: SolarSurplusConfigEntry) -> bool:
    raw_path = (entry.data.get(CONF_CONFIG_PATH) or "").strip()
    path = resolve_config_path(hass, raw_path) if raw_path else ""
    try:
        fallback = build_sources(entry.data.get(CONF_SOURCES) or {})
        loaded = await hass.async_add_executor_job(load_yaml_config, path, fallback)
    except ConfigError as err:
        raise ConfigEntryError(str(err)) from err

    manager = SolarSurplusManager(hass, entry, loaded)
    driver_cls = DRIVERS[entry.data.get(CONF_DRIVER, DEFAULT_DRIVER)]
    manager.driver = driver_cls(
        hass,
        region=entry.data[CONF_API_REGION],
        api_key=entry.data[CONF_API_KEY],
        api_secret=entry.data[CONF_API_SECRET],
        device_id=entry.data[CONF_DEVICE_ID],
        wallbox_cfg=lambda: manager.cfg.wallbox,
        local_host=entry.data.get(CONF_LOCAL_HOST),
        local_key=entry.data.get(CONF_LOCAL_KEY),
        local_version=float(entry.data.get(CONF_LOCAL_VERSION, "3.5")),
    )
    try:
        await manager.async_setup()
    except InvalidAuth as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except CannotConnect as err:
        raise ConfigEntryNotReady(str(err)) from err

    entry.runtime_data = manager
    entry.async_on_unload(manager.async_shutdown)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await manager.async_evaluate()
    return True


async def _async_reload(hass: HomeAssistant, entry: SolarSurplusConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SolarSurplusConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
