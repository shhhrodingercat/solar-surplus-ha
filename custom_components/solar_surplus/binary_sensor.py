"""Sensori binari: collegamento, ricarica, timer, telelavoro, scelta, problemi, allineamento."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .core import Mode
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager


class SolarBinarySensor(SolarSurplusEntity, BinarySensorEntity):
    def __init__(
        self,
        manager: SolarSurplusManager,
        key: str,
        name: str,
        getter: Callable[[SolarSurplusManager], bool | None],
        device_class: BinarySensorDeviceClass | None = None,
        requires_wallbox: bool = False,
        attributes: Callable[[SolarSurplusManager], dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(manager, key, name)
        self._getter = getter
        self._attributes = attributes
        self.requires_wallbox = requires_wallbox
        self._attr_device_class = device_class

    @property
    def is_on(self) -> bool | None:
        return self._getter(self.manager)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attributes(self.manager) if self._attributes else None


def _aligned(m: SolarSurplusManager) -> bool | None:
    if m.wallbox is None:
        return None
    return (m.controller.mode is not Mode.IDLE) == m.wallbox.charging


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    m = entry.runtime_data
    async_add_entities(
        [
            SolarBinarySensor(
                m,
                "connected",
                "Auto collegata",
                lambda m: m.wallbox.connected if m.wallbox else None,
                BinarySensorDeviceClass.PLUG,
                True,
            ),
            SolarBinarySensor(
                m,
                "charging",
                "In carica",
                lambda m: m.wallbox.charging if m.wallbox else None,
                BinarySensorDeviceClass.BATTERY_CHARGING,
                True,
            ),
            SolarBinarySensor(
                m, "stop_timer", "Timer di stop attivo", lambda m: m.controller.stop_timer_active
            ),
            SolarBinarySensor(m, "telework", "Domani telelavoro", lambda m: m.telework_tomorrow),
            SolarBinarySensor(
                m,
                "choice_matters",
                "Scelta per domani decisiva",
                lambda m: m.choice_matters,
            ),
            SolarBinarySensor(
                m, "aligned", "Decisione allineata alla wallbox", _aligned, requires_wallbox=True
            ),
            SolarBinarySensor(
                m,
                "problem",
                "Problema",
                lambda m: m.problem is not None or not m.wallbox_ok,
                BinarySensorDeviceClass.PROBLEM,
                attributes=lambda m: {"dettaglio": m.problem},
            ),
        ]
    )
