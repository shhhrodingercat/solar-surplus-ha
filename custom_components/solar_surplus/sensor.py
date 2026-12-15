"""Sensori: stato della wallbox, stime di potenza, decisioni, timer, energia di sessione."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SolarSurplusConfigEntry
from .core import Mode
from .entity import SolarSurplusEntity
from .manager import SolarSurplusManager


@dataclass(frozen=True)
class SensorSpec:
    key: str
    name: str
    value: Callable[[SolarSurplusManager], Any]
    device_class: SensorDeviceClass | None = None
    unit: str | None = None
    state_class: SensorStateClass | None = None
    requires_wallbox: bool = False
    icon: str | None = None
    precision: int | None = None


def _estimate(attr: str) -> Callable[[SolarSurplusManager], float | None]:
    def getter(manager: SolarSurplusManager) -> float | None:
        return getattr(manager.estimate, attr) if manager.estimate else None

    return getter


def _wallbox(attr: str) -> Callable[[SolarSurplusManager], Any]:
    def getter(manager: SolarSurplusManager) -> Any:
        return getattr(manager.wallbox, attr) if manager.wallbox else None

    return getter


SENSORS: tuple[SensorSpec, ...] = (
    SensorSpec(
        "work_state",
        "Stato wallbox",
        _wallbox("debug"),
        requires_wallbox=True,
        icon="mdi:ev-station",
    ),
    SensorSpec(
        "wallbox_power",
        "Potenza wallbox",
        _wallbox("power_w"),
        SensorDeviceClass.POWER,
        UnitOfPower.WATT,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    SensorSpec(
        "wallbox_voltage",
        "Tensione wallbox",
        _wallbox("voltage_v"),
        SensorDeviceClass.VOLTAGE,
        UnitOfElectricPotential.VOLT,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    SensorSpec(
        "wallbox_current",
        "Corrente reale",
        _wallbox("current_a"),
        SensorDeviceClass.CURRENT,
        UnitOfElectricCurrent.AMPERE,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    SensorSpec(
        "setpoint",
        "Corrente impostata",
        _wallbox("setpoint_a"),
        SensorDeviceClass.CURRENT,
        UnitOfElectricCurrent.AMPERE,
        SensorStateClass.MEASUREMENT,
        True,
    ),
    SensorSpec(
        "house_load",
        "Consumo casa stimato",
        _estimate("house_load_w"),
        SensorDeviceClass.POWER,
        UnitOfPower.WATT,
        SensorStateClass.MEASUREMENT,
        precision=0,
    ),
    SensorSpec(
        "gross_surplus",
        "Surplus lordo",
        _estimate("gross_surplus_w"),
        SensorDeviceClass.POWER,
        UnitOfPower.WATT,
        SensorStateClass.MEASUREMENT,
        precision=0,
    ),
    SensorSpec(
        "export",
        "Export al punto di consegna",
        _estimate("export_w"),
        SensorDeviceClass.POWER,
        UnitOfPower.WATT,
        SensorStateClass.MEASUREMENT,
        precision=0,
    ),
    SensorSpec(
        "import",
        "Import al punto di consegna",
        _estimate("import_w"),
        SensorDeviceClass.POWER,
        UnitOfPower.WATT,
        SensorStateClass.MEASUREMENT,
        precision=0,
    ),
)


class SolarSensor(SolarSurplusEntity, SensorEntity):
    def __init__(self, manager: SolarSurplusManager, spec: SensorSpec) -> None:
        super().__init__(manager, spec.key, spec.name)
        self._spec = spec
        self.requires_wallbox = spec.requires_wallbox
        self._attr_device_class = spec.device_class
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_state_class = spec.state_class
        self._attr_icon = spec.icon
        if spec.precision is not None:
            self._attr_suggested_display_precision = spec.precision

    @property
    def native_value(self) -> Any:
        value = self._spec.value(self.manager)
        return round(value, 1) if isinstance(value, float) else value


class ModeSensor(SolarSurplusEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [mode.value for mode in Mode]
    _attr_icon = "mdi:state-machine"

    def __init__(self, manager: SolarSurplusManager) -> None:
        super().__init__(manager, "mode", "Modalità attiva")

    @property
    def native_value(self) -> str:
        return self.manager.controller.mode.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"dry_run": self.manager.dry_run}


class LastDecisionSensor(SolarSurplusEntity, SensorEntity):
    _attr_icon = "mdi:text-box-outline"

    def __init__(self, manager: SolarSurplusManager) -> None:
        super().__init__(manager, "last_decision", "Ultima decisione")

    @property
    def native_value(self) -> str | None:
        return self.manager.log[0]["message"][:255] if self.manager.log else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"log": list(self.manager.log)[:20]}


class StartStatusSensor(SolarSurplusEntity, SensorEntity):
    _attr_icon = "mdi:help-circle-outline"

    def __init__(self, manager: SolarSurplusManager) -> None:
        super().__init__(manager, "start_status", "Stato avvio solare")

    @property
    def native_value(self) -> str | None:
        status = self.manager.start_status
        return status[1][:255] if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.manager.start_status
        return {"categoria": status[0] if status else None}


class TimestampSensor(SolarSurplusEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(
        self,
        manager: SolarSurplusManager,
        key: str,
        name: str,
        getter: Callable[[SolarSurplusManager], datetime | None],
        icon: str,
    ) -> None:
        super().__init__(manager, key, name)
        self._getter = getter
        self._attr_icon = icon

    @property
    def native_value(self) -> datetime | None:
        return self._getter(self.manager)


class SessionEnergySensor(SolarSurplusEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(self, manager: SolarSurplusManager, key: str, name: str, solar: bool) -> None:
        super().__init__(manager, key, name)
        self._solar = solar

    @property
    def native_value(self) -> float:
        value = self.manager.session_solar_kwh if self._solar else self.manager.session_grid_kwh
        return round(value, 3)

    @property
    def last_reset(self) -> datetime | None:
        return self.manager.session_start


async def async_setup_entry(
    hass: HomeAssistant, entry: SolarSurplusConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    manager = entry.runtime_data
    entities: list[SolarSurplusEntity] = [SolarSensor(manager, spec) for spec in SENSORS]
    entities += [
        ModeSensor(manager),
        LastDecisionSensor(manager),
        StartStatusSensor(manager),
        TimestampSensor(
            manager,
            "stop_deadline",
            "Scadenza timer di stop",
            lambda m: m.controller.stop_deadline,
            "mdi:timer-sand",
        ),
        TimestampSensor(
            manager,
            "next_ready",
            "Prossima auto pronta",
            lambda m: m.next_ready_time,
            "mdi:car-clock",
        ),
        TimestampSensor(
            manager,
            "night_start",
            "Prossimo avvio notte",
            lambda m: m.night_plan_start,
            "mdi:weather-night",
        ),
        SessionEnergySensor(manager, "session_solar", "Energia sessione da solare", True),
        SessionEnergySensor(manager, "session_grid", "Energia sessione da rete", False),
    ]
    async_add_entities(entities)
