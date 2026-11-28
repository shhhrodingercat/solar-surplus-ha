"""Interruttori: dry-run, gestione abilitata, salto della notte, reboot prima dell'avvio."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager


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
    ) -> None:
        super().__init__(manager, key, name)
        self._getter = getter
        self._setter = setter
        self._attr_icon = icon
        self._attr_entity_category = category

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
    async_add_entities(
        [
            SolarSwitch(
                m, "dry_run", "Dry-run", lambda m: m.dry_run, m.async_set_dry_run, "mdi:test-tube"
            ),
            SolarSwitch(
                m,
                "enabled",
                "Gestione abilitata",
                lambda m: m.enabled,
                m.async_set_enabled,
                "mdi:power",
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
                "reboot_before_start",
                "Riavvio prima dell'avvio",
                lambda m: m.cfg.wallbox.reboot_before_start,
                m.async_set_reboot,
                "mdi:restart",
                EntityCategory.CONFIG,
            ),
        ]
    )
