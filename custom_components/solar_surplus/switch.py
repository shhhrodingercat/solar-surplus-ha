"""Interruttori: dry-run, salto della notte, serve l'auto, ferie, reboot prima dell'avvio."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .core import DAYS
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager
from .settings import DAY_LABELS_IT


class SolarSwitch(SolarSurplusEntity, SwitchEntity):
    def __init__(
        self,
        manager: SolarSurplusManager,
        key: str,
        name: str,
        getter: Callable[[SolarSurplusManager], bool],
        setter: Callable[[bool], Awaitable[None]],
        icon: str,
        category: EntityCategory | None = None,
        attributes: Callable[[SolarSurplusManager], dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(manager, key, name)
        self._getter = getter
        self._setter = setter
        self._attributes = attributes
        self._attr_icon = icon
        self._attr_entity_category = category

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attributes(self.manager) if self._attributes else None

    @property
    def is_on(self) -> bool:
        return self._getter(self.manager)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._setter(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._setter(False)


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    m = entry.runtime_data
    day_switches = [
        SolarSwitch(
            m,
            f"day_{day}",
            f"Auto pronta {DAY_LABELS_IT[day]}",
            lambda m, day=day: m.day_enabled(day),
            lambda value, day=day: m.async_set_day_enabled(day, value),
            "mdi:calendar-check",
            EntityCategory.CONFIG,
        )
        for day in DAYS
    ]
    async_add_entities(
        [
            *day_switches,
            SolarSwitch(
                m, "dry_run", "Dry-run", lambda m: m.dry_run, m.async_set_dry_run, "mdi:test-tube"
            ),
            SolarSwitch(
                m,
                "skip_night",
                "Salta la notte di stasera",
                lambda m: m.skip_night,
                m.async_set_skip_night,
                "mdi:weather-night-partly-cloudy",
            ),
            SolarSwitch(
                m,
                "need_tomorrow",
                "Domani serve l'auto",
                lambda m: m.need_tomorrow,
                m.async_set_need_tomorrow,
                "mdi:car-clock",
                attributes=lambda m: m.need_attributes,
            ),
            SolarSwitch(
                m, "vacation", "In ferie", lambda m: m.vacation, m.async_set_vacation, "mdi:beach"
            ),
            SolarSwitch(
                m,
                "reboot_before_start",
                "Riavvio prima dell'avvio",
                lambda m: m.cfg.wallbox.reboot_before_start,
                m.async_set_reboot,
                "mdi:restart",
                EntityCategory.CONFIG,
            ),
        ]
    )
