"""Entità di base: si aggiornano quando il manager notifica un cambiamento."""

from __future__ import annotations

from homeassistant.helpers.entity import Entity

from .manager import SolarSurplusManager


class SolarSurplusEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    requires_wallbox = False

    def __init__(self, manager: SolarSurplusManager, key: str, name: str) -> None:
        self.manager = manager
        self.key = key
        self._attr_unique_id = f"{manager.entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = manager.device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.manager.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self.manager.wallbox_ok if self.requires_wallbox else True
