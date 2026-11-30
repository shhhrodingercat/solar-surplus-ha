"""Orari in cui l'auto deve essere pronta: predefinito e per ogni giorno della settimana."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .core import DAYS
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager
from .settings import DAY_LABELS_IT


def _to_time(value: str) -> time:
    hours, minutes = value.split(":")[:2]
    return time(int(hours), int(minutes))


class ReadyTime(SolarSurplusEntity, TimeEntity):
    _attr_icon = "mdi:clock-check-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        manager: SolarSurplusManager,
        key: str,
        name: str,
        getter: Callable[[SolarSurplusManager], str],
        setter: Callable[[str], Awaitable[None]],
    ) -> None:
        super().__init__(manager, key, name)
        self._getter = getter
        self._setter = setter

    @property
    def native_value(self) -> time:
        return _to_time(self._getter(self.manager))

    async def async_set_value(self, value: time) -> None:
        await self._setter(f"{value.hour:02d}:{value.minute:02d}")


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    m = entry.runtime_data
    entities = [
        ReadyTime(
            m,
            "ready_time",
            "Ora predefinita auto pronta",
            lambda m: m.cfg.night.ready_time,
            m.async_set_ready_time,
        )
    ]
    entities += [
        ReadyTime(
            m,
            f"ready_time_{day}",
            f"Ora auto pronta {DAY_LABELS_IT[day]}",
            lambda m, day=day: m.day_ready_time(day),
            lambda value, day=day: m.async_set_day_time(day, value),
        )
        for day in DAYS
    ]
    async_add_entities(entities)
