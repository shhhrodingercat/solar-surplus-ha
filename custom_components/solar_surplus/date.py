"""Data di rientro dalle ferie."""

from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .entity import SolarSurplusEntity


class VacationReturn(SolarSurplusEntity, DateEntity):
    """Primo giorno in cui torna a valere la programmazione: le ferie si chiudono da sole."""

    _attr_icon = "mdi:calendar-arrow-left"

    @property
    def native_value(self) -> date | None:
        return self.manager.vacation_return

    async def async_set_value(self, value: date) -> None:
        await self.manager.async_set_vacation_return(value)


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities(
        [VacationReturn(entry.runtime_data, "vacation_return", "Rientro dalle ferie")]
    )
