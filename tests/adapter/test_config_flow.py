from __future__ import annotations

from homeassistant.data_entry_flow import FlowResultType

from custom_components.solar_surplus.const import (
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    CONF_SOURCES,
    DOMAIN,
)
from custom_components.solar_surplus.drivers import CannotConnect, InvalidAuth

from .conftest import FakeDriver, set_sources

CREDENTIALS = {
    CONF_API_REGION: "eu",
    CONF_API_KEY: "k",
    CONF_API_SECRET: "s",
    CONF_DEVICE_ID: "dev123",
}
SOURCES = {"production": "sensor.micro_inverter_power", "meter": "sensor.contatore_potenza"}


async def credentials_step(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(result["flow_id"], CREDENTIALS)


async def test_works_without_any_file(hass, fake_driver):
    set_sources(hass)
    result = await credentials_step(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "sources"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SOURCES)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CONFIG_PATH] == ""
    assert result["data"][CONF_SOURCES]["meter"] == "sensor.contatore_potenza"
    assert result["data"][CONF_SOURCES].get("car_battery") is None
    entry = result["result"]
    await hass.async_block_till_done()
    assert hass.states.get("switch.solar_surplus_dry_run").state == "on"
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_optional_yaml_file_is_accepted(hass, fake_driver, yaml_path):
    set_sources(hass)
    result = await credentials_step(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SOURCES, CONF_CONFIG_PATH: str(yaml_path)}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.config_entries.async_unload(result["result"].entry_id)
    await hass.async_block_till_done()


async def test_a_wrong_yaml_path_is_reported_on_the_sources_step(hass, fake_driver, tmp_path):
    result = await credentials_step(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**SOURCES, CONF_CONFIG_PATH: str(tmp_path / "manca.yaml")}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_CONFIG_PATH: "invalid_config"}


async def test_wrong_credentials(hass, fake_driver):
    FakeDriver.read_error = InvalidAuth()
    result = await credentials_step(hass)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "invalid_auth"}


async def test_unreachable_device(hass, fake_driver):
    FakeDriver.read_error = CannotConnect("no")
    result = await credentials_step(hass)
    assert result["errors"] == {"base": "cannot_connect"}
