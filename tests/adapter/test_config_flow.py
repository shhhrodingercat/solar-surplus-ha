from __future__ import annotations

import pytest
from homeassistant.data_entry_flow import FlowResultType

from custom_components.solar_surplus.const import (
    CONF_API_KEY,
    CONF_API_REGION,
    CONF_API_SECRET,
    CONF_CONFIG_PATH,
    CONF_DEVICE_ID,
    CONF_INITIAL_SETTINGS,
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
NET_ABS = {"production": "sensor.micro_inverter_power", "meter": "sensor.contatore_potenza"}


async def credentials_step(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(result["flow_id"], CREDENTIALS)


async def configure(hass, flow_id, data):
    return await hass.config_entries.flow.async_configure(flow_id, data)


async def through_sources(hass, profile, sources, extras=None):
    """Percorre credenziali, schema di misura, sensori ed extra: ritorna il passo successivo."""
    result = await credentials_step(hass)
    assert result["step_id"] == "measure"
    result = await configure(hass, result["flow_id"], {"profile": profile})
    assert result["step_id"] == f"sources_{profile}"
    result = await configure(hass, result["flow_id"], sources)
    assert result["step_id"] == "check"
    result = await configure(hass, result["flow_id"], {"ok": True})
    assert result["step_id"] == "extras"
    return await configure(hass, result["flow_id"], extras or {})


async def finish(hass, result):
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(result["result"].entry_id)
    await hass.async_block_till_done()


async def test_works_without_any_file_and_without_thresholds(hass, fake_driver):
    set_sources(hass)
    result = await through_sources(hass, "net_abs", NET_ABS)
    assert result["step_id"] == "ask_thresholds"
    result = await configure(hass, result["flow_id"], {"set_thresholds": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data[CONF_CONFIG_PATH] == "" and CONF_INITIAL_SETTINGS not in data
    assert data[CONF_SOURCES]["profile"] == "net_abs"
    assert data[CONF_SOURCES]["meter"] == "sensor.contatore_potenza"
    assert "car_battery" not in data[CONF_SOURCES]
    await hass.async_block_till_done()
    assert hass.states.get("switch.solar_surplus_dry_run").state == "on"
    assert float(hass.states.get("number.solar_surplus_avvio_solare_export").state) == 300
    await finish(hass, result)


THRESHOLDS = {
    "start_export_w": 450,
    "stop_import_w": 700,
    "boost_export_w": 1500,
    "stop_delay_min": 30,
    "base_current_a": 6,
    "boost_current_a": 8,
    "night_min_battery_pct": 60,
    "night_current_a": 12,
    "battery_capacity_kwh": 52,
    "ready_time": "06:45:00",
}


async def test_thresholds_chosen_in_the_flow_are_applied(hass, fake_driver):
    set_sources(hass)
    result = await through_sources(hass, "net_abs", NET_ABS)
    result = await configure(hass, result["flow_id"], {"set_thresholds": True})
    assert result["step_id"] == "thresholds"
    result = await configure(hass, result["flow_id"], THRESHOLDS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_INITIAL_SETTINGS]["solar.start_export_w"] == 450
    await hass.async_block_till_done()
    assert float(hass.states.get("number.solar_surplus_avvio_solare_export").state) == 450
    assert float(hass.states.get("number.solar_surplus_capacita_batteria_auto").state) == 52
    assert hass.states.get("time.solar_surplus_ora_predefinita_auto_pronta").state == "06:45:00"
    await finish(hass, result)


async def test_inconsistent_thresholds_are_rejected(hass, fake_driver):
    result = await through_sources(hass, "net_abs", NET_ABS)
    result = await configure(hass, result["flow_id"], {"set_thresholds": True})
    result = await configure(
        hass, result["flow_id"], {**THRESHOLDS, "base_current_a": 10, "boost_current_a": 7}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_thresholds"}


@pytest.mark.parametrize(
    ("profile", "sources", "expected"),
    [
        ("house_signed", {"meter": "sensor.contatore_potenza"}, {"invert_sign": False}),
        (
            "grid_signed",
            {"meter": "sensor.contatore_potenza", "invert_sign": True},
            {"invert_sign": True},
        ),
        (
            "load_gross",
            {
                "production": "sensor.micro_inverter_power",
                "meter": "sensor.contatore_potenza",
                "consumption_includes_wallbox": True,
            },
            {"consumption_includes_wallbox": True},
        ),
        (
            "export_import",
            {"export": "sensor.export_rete", "import": "sensor.prelievo_rete"},
            {"export": "sensor.export_rete", "import": "sensor.prelievo_rete"},
        ),
    ],
)
async def test_every_measurement_scheme_can_be_configured(
    hass, fake_driver, profile, sources, expected
):
    result = await through_sources(hass, profile, sources)
    result = await configure(hass, result["flow_id"], {"set_thresholds": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    stored = result["data"][CONF_SOURCES]
    assert stored["profile"] == profile
    for key, value in expected.items():
        assert stored[key] == value
    await finish(hass, result)


async def test_extras_are_stored_and_optional_yaml_is_accepted(hass, fake_driver, yaml_path):
    extras = {
        "car_battery": "sensor.hb176fk_batteria",
        "telework_calendar": "calendar.telelavoro",
        CONF_CONFIG_PATH: str(yaml_path),
    }
    result = await through_sources(hass, "net_abs", NET_ABS, extras)
    assert result["step_id"] == "schedule"
    result = await configure(hass, result["flow_id"], {"days": ["mon", "tue", "wed", "thu", "fri"]})
    result = await configure(hass, result["flow_id"], {"set_thresholds": False})
    assert result["data"][CONF_SOURCES]["car_battery"] == "sensor.hb176fk_batteria"
    assert result["data"][CONF_CONFIG_PATH] == str(yaml_path)
    await finish(hass, result)


async def test_a_wrong_yaml_path_is_reported_on_the_extras_step(hass, fake_driver, tmp_path):
    result = await through_sources(
        hass, "net_abs", NET_ABS, {CONF_CONFIG_PATH: str(tmp_path / "manca.yaml")}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "extras"
    assert result["errors"] == {CONF_CONFIG_PATH: "invalid_config"}


async def test_wrong_credentials(hass, fake_driver):
    FakeDriver.read_error = InvalidAuth()
    result = await credentials_step(hass)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "invalid_auth"}


async def test_unreachable_device(hass, fake_driver):
    FakeDriver.read_error = CannotConnect("no")
    result = await credentials_step(hass)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_flow_changes_the_measurement_scheme(hass, integration):
    result = await hass.config_entries.options.async_init(integration.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "measure_start"}
    )
    assert result["step_id"] == "measure"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"profile": "grid_signed"}
    )
    assert result["step_id"] == "sources_grid_signed"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"meter": "sensor.contatore_potenza", "invert_sign": True}
    )
    assert result["step_id"] == "check"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"ok": True})
    assert result["step_id"] == "extras"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    stored = integration.data[CONF_SOURCES]
    assert stored["profile"] == "grid_signed" and stored["invert_sign"] is True
    assert integration.runtime_data.cfg.estimator.profile == "grid_signed"


async def test_weekly_schedule_chosen_in_the_flow_is_applied(hass, fake_driver):
    set_sources(hass)
    result = await through_sources(
        hass, "net_abs", NET_ABS, {"car_battery": "sensor.hb176fk_batteria"}
    )
    assert result["step_id"] == "schedule"
    result = await configure(hass, result["flow_id"], {"days": ["tue", "thu", "sat"]})
    assert result["step_id"] == "ask_thresholds"
    result = await configure(hass, result["flow_id"], {"set_thresholds": False})
    initial = result["data"][CONF_INITIAL_SETTINGS]
    assert initial["night.day.tue.enabled"] is True and initial["night.day.mon.enabled"] is False
    await hass.async_block_till_done()
    assert result["result"].runtime_data.cfg.night.days == ["tue", "thu", "sat"]
    assert hass.states.get("switch.solar_surplus_auto_pronta_il_sabato").state == "on"
    assert hass.states.get("switch.solar_surplus_auto_pronta_il_lunedi").state == "off"
    await finish(hass, result)


async def test_schedule_step_is_skipped_without_the_car_battery(hass, fake_driver):
    result = await through_sources(hass, "net_abs", NET_ABS)
    assert result["step_id"] == "ask_thresholds"


async def test_the_check_step_shows_what_the_sensors_read(hass, fake_driver):
    hass.config.language = "it"
    hass.states.async_set("sensor.exp", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.imp", "350", {"unit_of_measurement": "W"})
    result = await credentials_step(hass)
    result = await configure(hass, result["flow_id"], {"profile": "export_import"})
    result = await configure(
        hass, result["flow_id"], {"export": "sensor.exp", "import": "sensor.imp"}
    )
    assert result["step_id"] == "check"
    placeholders = result["description_placeholders"]
    assert "sensor.exp" in placeholders["readings"] and "350 W" in placeholders["readings"]
    assert "prelevando circa 350 W" in placeholders["result"]


async def test_check_step_reports_unreadable_sensors_and_can_go_back(hass, fake_driver):
    hass.config.language = "it"
    result = await credentials_step(hass)
    result = await configure(hass, result["flow_id"], {"profile": "net_abs"})
    result = await configure(hass, result["flow_id"], NET_ABS)  # sensori inesistenti
    assert result["step_id"] == "check"
    assert "non disponibile" in result["description_placeholders"]["readings"]
    assert "Non riesco a leggere" in result["description_placeholders"]["result"]
    result = await configure(hass, result["flow_id"], {"ok": False})
    assert result["step_id"] == "measure"


async def test_check_step_for_a_signed_meter_tells_the_direction(hass, fake_driver):
    hass.config.language = "it"
    hass.states.async_set("sensor.rete", "-1.2", {"unit_of_measurement": "kW"})
    result = await credentials_step(hass)
    result = await configure(hass, result["flow_id"], {"profile": "grid_signed"})
    result = await configure(hass, result["flow_id"], {"meter": "sensor.rete"})
    assert "immettendo circa 1200 W" in result["description_placeholders"]["result"]
    # convenzione opposta: ora lo stesso numero significa prelievo
    result = await configure(hass, result["flow_id"], {"ok": False})
    result = await configure(hass, result["flow_id"], {"profile": "grid_signed"})
    result = await configure(hass, result["flow_id"], {"meter": "sensor.rete", "invert_sign": True})
    assert "prelevando circa 1200 W" in result["description_placeholders"]["result"]


async def test_check_step_speaks_english_when_home_assistant_does(hass, fake_driver):
    hass.states.async_set("sensor.rete", "-1.2", {"unit_of_measurement": "kW"})
    result = await credentials_step(hass)
    result = await configure(hass, result["flow_id"], {"profile": "grid_signed"})
    result = await configure(hass, result["flow_id"], {"meter": "sensor.rete"})
    assert "feeding about 1200 W into the grid" in result["description_placeholders"]["result"]


async def test_options_flow_sets_and_clears_local_control(hass, integration):
    result = await hass.config_entries.options.async_init(integration.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "local"}
    )
    assert result["step_id"] == "local"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"local_host": "192.168.88.98", "local_key": "k" * 16, "local_version": "3.5"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert integration.data["local_host"] == "192.168.88.98"
    assert integration.data["local_key"] == "k" * 16

    result = await hass.config_entries.options.async_init(integration.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "local"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"local_host": "", "local_version": "3.5"}
    )
    await hass.async_block_till_done()
    assert "local_host" not in integration.data and "local_key" not in integration.data
