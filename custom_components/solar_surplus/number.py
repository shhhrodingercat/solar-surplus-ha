"""Soglie e parametri modificabili dall'interfaccia."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager
from .settings import NUMBER_SPECS, NumberSpec


class SettingNumber(SolarSurplusEntity, NumberEntity):
    def __init__(self, manager: SolarSurplusManager, spec: NumberSpec) -> None:
        super().__init__(manager, spec.key.replace(".", "_"), spec.name)
        self._spec = spec
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_icon = spec.icon
        self._attr_mode = NumberMode.SLIDER if spec.slider else NumberMode.BOX
        self._attr_entity_category = EntityCategory.CONFIG if spec.config else None

    @property
    def native_value(self) -> float:
        return float(self.manager.get_number(self._spec.key))

    async def async_set_native_value(self, value: float) -> None:
        await self.manager.async_set_number(self._spec.key, value)


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([SettingNumber(entry.runtime_data, spec) for spec in NUMBER_SPECS])
