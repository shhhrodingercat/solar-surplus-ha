"""Fixture per i test dell'integrazione (richiedono pytest-homeassistant-custom-component)."""

from __future__ import annotations

import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.solar_surplus.const import (  # noqa: E402
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    CONF_SOURCES,
    DOMAIN,
)
from custom_components.solar_surplus.drivers import (  # noqa: E402
    DRIVERS,
    WallboxDriver,
    WallboxState,
)

EXAMPLES = ROOT / "examples"


def make_state(**overrides) -> WallboxState:
    base = dict(
        work_state=200,
        debug="Connected",
        connected=True,
        charging=False,
        setpoint_a=6,
        do_charge=False,
        power_w=0.0,
        voltage_v=230.0,
        current_a=0.0,
    )
    base.update(overrides)
    return WallboxState(**base)


class FakeDriver(WallboxDriver):
    """Driver finto: registra i comandi e restituisce uno stato configurabile."""

    state: WallboxState = make_state()
    calls: list[tuple] = []
    read_error: Exception | None = None
    stop_note: str | None = None

    def __init__(self, hass, **kwargs) -> None:
        self.kwargs = kwargs

    @classmethod
    def reset(cls) -> None:
        cls.state = make_state()
        cls.calls = []
        cls.read_error = None
        cls.stop_note = None

    async def async_read(self) -> WallboxState:
        if FakeDriver.read_error is not None:
            raise FakeDriver.read_error
        return FakeDriver.state

    async def async_set_current(self, amps: int) -> None:
        FakeDriver.calls.append(("set_current", amps))
        FakeDriver.state = replace(FakeDriver.state, setpoint_a=amps)

    async def async_start(self, amps: int) -> None:
        FakeDriver.calls.append(("start", amps))

    async def async_stop(self) -> str | None:
        FakeDriver.calls.append(("stop",))
        return FakeDriver.stop_note

    async def async_reboot(self) -> None:
        FakeDriver.calls.append(("reboot",))

    @property
    def start_latency_s(self) -> float:
        return 150.0


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def fake_driver(monkeypatch):
    FakeDriver.reset()
    monkeypatch.setitem(DRIVERS, "tuya_cloud", FakeDriver)
    return FakeDriver


def set_sources(hass, *, production="1400", meter="0.9", sun="above_horizon", battery="30"):
    hass.states.async_set("sensor.micro_inverter_power", production, {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.contatore_potenza", meter, {"unit_of_measurement": "kW"})
    hass.states.async_set("sun.sun", sun)
    hass.states.async_set("sensor.hb176fk_batteria", battery, {"unit_of_measurement": "%"})


SOURCES = {
    "production": "sensor.micro_inverter_power",
    "meter": "sensor.contatore_potenza",
    "sun": "sun.sun",
    "car_battery": "sensor.hb176fk_batteria",
    "telework_calendar": "calendar.telelavoro",
}


def entry_data(config_path="") -> dict:
    return {
        CONF_API_REGION: "eu",
        CONF_API_KEY: "key",
        CONF_API_SECRET: "secret",
        CONF_DEVICE_ID: "dev123",
        CONF_SOURCES: dict(SOURCES),
        CONF_CONFIG_PATH: str(config_path) if config_path else "",
    }


@pytest.fixture
def yaml_path(tmp_path):
    path = tmp_path / "solar_surplus.yaml"
    shutil.copy(EXAMPLES / "solar_surplus.yaml", path)
    return path


@pytest.fixture
async def integration(hass, fake_driver):
    set_sources(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=entry_data(), unique_id="dev123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
