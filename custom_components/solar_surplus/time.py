"""Orario in cui l'auto deve essere pronta al mattino."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager


class ReadyTime(SolarSurplusEntity, TimeEntity):
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, manager: SolarSurplusManager) -> None:
        super().__init__(manager, "ready_time", "Auto pronta alle")

    @property
    def native_value(self) -> time:
        hours, minutes = self.manager.cfg.night.ready_time.split(":")[:2]
        return time(int(hours), int(minutes))

    async def async_set_value(self, value: time) -> None:
        await self.manager.async_set_ready_time(f"{value.hour:02d}:{value.minute:02d}")


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([ReadyTime(entry.runtime_data)])
