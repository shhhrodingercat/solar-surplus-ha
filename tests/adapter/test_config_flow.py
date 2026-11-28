from __future__ import annotations

from homeassistant.data_entry_flow import FlowResultType

from custom_components.solar_surplus.const import (
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    DOMAIN,
)
from custom_components.solar_surplus.drivers import CannotConnect, InvalidAuth

from .conftest import FakeDriver, set_sources


def user_input(path):
    return {
        CONF_API_REGION: "eu",
        CONF_API_KEY: "k",
        CONF_API_SECRET: "s",
        CONF_DEVICE_ID: "dev123",
        CONF_CONFIG_PATH: str(path),
    }


async def start(hass, path):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input(path))


async def test_creates_an_entry(hass, fake_driver, yaml_path):
    set_sources(hass)
    result = await start(hass, yaml_path)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["device_id"] == "dev123"
    await hass.config_entries.async_unload(result["result"].entry_id)
    await hass.async_block_till_done()


async def test_wrong_credentials(hass, fake_driver, yaml_path):
    FakeDriver.read_error = InvalidAuth()
    result = await start(hass, yaml_path)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "invalid_auth"}


async def test_unreachable_device(hass, fake_driver, yaml_path):
    FakeDriver.read_error = CannotConnect("no")
    result = await start(hass, yaml_path)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_missing_yaml_file(hass, fake_driver, tmp_path):
    result = await start(hass, tmp_path / "manca.yaml")
    assert result["errors"] == {CONF_CONFIG_PATH: "invalid_config"}
