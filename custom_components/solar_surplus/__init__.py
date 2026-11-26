"""Solar Surplus.

Fase 0: contiene solo il core puro (cartella `core`) e gli strumenti di replay.
L'adattatore per Home Assistant (config flow, entità, driver Tuya) arriva nella fase 1.
"""

from __future__ import annotations

import homeassistant.helpers.config_validation as cv
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registra il dominio senza creare entità."""
    hass.data.setdefault(DOMAIN, {})
    return True
