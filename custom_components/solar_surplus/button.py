"""Pulsanti: riavvio della wallbox e ripristino delle impostazioni dal YAML."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager


class SolarButton(SolarSurplusEntity, ButtonEntity):
    def __init__(
        self,
        manager: SolarSurplusManager,
        key: str,
        name: str,
        action: Callable[[], Awaitable[None]],
        icon: str,
        config: bool = True,
    ) -> None:
        super().__init__(manager, key, name)
        self._action = action
        self._attr_icon = icon
        self._attr_entity_category = EntityCategory.CONFIG if config else None

    async def async_press(self) -> None:
        await self._action()


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    m = entry.runtime_data
    async_add_entities(
        [
            SolarButton(
                m, "manual_start", "Avvia ricarica", m.async_manual_start, "mdi:play-circle", False
            ),
            SolarButton(
                m, "manual_stop", "Ferma ricarica", m.async_manual_stop, "mdi:stop-circle", False
            ),
            SolarButton(
                m, "reboot", "Riavvia wallbox", m.async_reboot_wallbox, "mdi:restart-alert"
            ),
            SolarButton(
                m,
                "reset_settings",
                "Ripristina impostazioni da YAML",
                m.async_reset_settings,
                "mdi:backup-restore",
            ),
        ]
    )
