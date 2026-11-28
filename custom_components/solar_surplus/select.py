"""Modo di controllo: automatico o manuale."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager
from .settings import CONTROL_MODES


class ControlModeSelect(SolarSurplusEntity, SelectEntity):
    _attr_options = list(CONTROL_MODES)
    _attr_icon = "mdi:hand-back-right"

    def __init__(self, manager: SolarSurplusManager) -> None:
        super().__init__(manager, "control_mode", "Modo di controllo")

    @property
    def current_option(self) -> str:
        return self.manager.control_mode

    async def async_select_option(self, option: str) -> None:
        await self.manager.async_set_control_mode(option)


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ControlModeSelect(entry.runtime_data)])
