from __future__ import annotations

import re
from datetime import timedelta

import pytest
import yaml
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.solar_surplus.core import Mode

from .conftest import EXAMPLES, FakeDriver, make_state, set_sources

ENTITY_RE = re.compile(r"^(sensor|binary_sensor|number|switch|select|button|time)\.[a-z0-9_]+$")


def dashboard_entities() -> set[str]:
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str) and ENTITY_RE.match(node):
            found.add(node)

    walk(yaml.safe_load((EXAMPLES / "dashboard.yaml").read_text()))
    return found


def manager_of(entry):
    return entry.runtime_data


async def call(hass, domain, service, entity_id, **data):
    await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)


async def test_every_entity_in_the_dashboard_exists(hass, integration):
    missing = sorted(e for e in dashboard_entities() if hass.states.get(e) is None)
    assert missing == []


async def test_starts_in_dry_run_and_sends_nothing(hass, integration):
    assert hass.states.get("switch.solar_surplus_dry_run").state == "on"
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "solar"
    assert FakeDriver.calls == []
    assert "[DRY-RUN]" in hass.states.get("sensor.solar_surplus_ultima_decisione").state
    assert float(hass.states.get("sensor.solar_surplus_export_al_punto_di_consegna").state) == 900


async def test_leaving_dry_run_sends_the_start_command(hass, integration):
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    assert FakeDriver.calls == [("start", 6)]
    assert "[ESEGUITO]" in hass.states.get("sensor.solar_surplus_ultima_decisione").state


async def test_threshold_number_changes_behaviour_and_is_validated(hass, integration):
    mgr = manager_of(integration)
    await call(hass, "number", "set_value", "number.solar_surplus_avvio_solare_export", value=1500)
    assert mgr.cfg.solar.start_export_w == 1500
    with pytest.raises(ServiceValidationError):
        await call(
            hass, "number", "set_value", "number.solar_surplus_corrente_solare_base", value=12
        )
    assert mgr.cfg.solar.base_current_a == 6
    await call(hass, "button", "press", "button.solar_surplus_ripristina_impostazioni_da_yaml")
    assert mgr.cfg.solar.start_export_w == 300


async def test_missing_source_blocks_decisions_and_reports_a_problem(hass, integration):
    hass.states.async_set("sensor.micro_inverter_power", "unavailable")
    await manager_of(integration).async_evaluate()
    problem = hass.states.get("binary_sensor.solar_surplus_problema")
    assert problem.state == "on" and "produzione" in problem.attributes["dettaglio"]
    hass.states.async_set("sensor.micro_inverter_power", "1400", {"unit_of_measurement": "W"})
    await manager_of(integration).async_evaluate()
    assert hass.states.get("binary_sensor.solar_surplus_problema").state == "off"


async def test_cloud_outage_makes_wallbox_entities_unavailable(hass, integration):
    from custom_components.solar_surplus.drivers import CannotConnect

    FakeDriver.read_error = CannotConnect("giù")
    await manager_of(integration)._poll()
    assert hass.states.get("sensor.solar_surplus_potenza_wallbox").state == "unavailable"
    assert hass.states.get("binary_sensor.solar_surplus_problema").state == "on"
    FakeDriver.read_error = None
    await manager_of(integration)._poll()
    assert hass.states.get("sensor.solar_surplus_potenza_wallbox").state == "0.0"


async def test_failed_start_is_detected_and_controller_resets(hass, integration):
    mgr = manager_of(integration)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    assert mgr.controller.mode is Mode.SOLAR and mgr._pending_start_deadline is not None
    mgr._pending_start_deadline = dt_util.utcnow() - timedelta(seconds=1)
    set_sources(hass, production="0", meter="0.1")  # niente surplus: non riparte subito
    await mgr.async_evaluate()
    assert mgr.controller.mode is Mode.IDLE
    assert "start_failed" in [e["code"] for e in mgr.log]


async def test_manual_mode_from_the_select(hass, integration):
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    FakeDriver.calls.clear()
    await call(hass, "number", "set_value", "number.solar_surplus_corrente_manuale", value=12)
    await call(
        hass, "select", "select_option", "select.solar_surplus_modo_di_controllo", option="Manuale"
    )
    assert ("start", 12) in FakeDriver.calls
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "manual"
    await call(
        hass,
        "select",
        "select_option",
        "select.solar_surplus_modo_di_controllo",
        option="Automatico",
    )
    assert ("stop",) in FakeDriver.calls


async def test_session_survives_a_reload(hass, integration):
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    FakeDriver.state = make_state(work_state=300, charging=True, power_w=1200)
    await manager_of(integration)._poll()
    await hass.config_entries.async_reload(integration.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "solar"
    assert hass.states.get("switch.solar_surplus_dry_run").state == "off"


async def test_night_plan_and_start(hass, integration):
    mgr = manager_of(integration)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    # arriva sera: si ferma la sessione solare e si pianifica la notte
    set_sources(hass, production="0", meter="0.1", sun="below_horizon", battery="30")
    await mgr.async_evaluate()
    FakeDriver.calls.clear()
    await mgr._night_plan(dt_util.now())
    assert mgr.night_plan_start is not None
    assert hass.states.get("sensor.solar_surplus_prossimo_avvio_notte").state != "unknown"
    await mgr._night_start(dt_util.utcnow())
    assert mgr.controller.mode is Mode.NIGHT
    assert ("start", 10) in FakeDriver.calls


async def test_telework_flag_from_calendar(hass, integration):
    from homeassistant.core import SupportsResponse

    async def get_events(call):
        return {"calendar.telelavoro": {"events": [{"summary": "Telelavoro"}]}}

    hass.services.async_register(
        "calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY
    )
    await manager_of(integration)._telework_check(dt_util.utcnow())
    assert hass.states.get("binary_sensor.solar_surplus_domani_telelavoro_o_weekend").state == "on"
    assert manager_of(integration).telework_tomorrow


async def test_night_skipped_when_telework(hass, integration):
    mgr = manager_of(integration)
    mgr.telework_tomorrow = True
    await mgr._night_plan(dt_util.now())
    assert mgr.night_plan_start is None
    assert "night_not_needed" in [e["code"] for e in mgr.log]


async def test_optional_yaml_overrides_the_defaults(hass, fake_driver, tmp_path):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.solar_surplus.const import DOMAIN

    from .conftest import entry_data

    path = tmp_path / "cfg.yaml"
    path.write_text("solar:\n  start_export_w: 1234\n")
    set_sources(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=entry_data(path), unique_id="dev123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.cfg.solar.start_export_w == 1234
    assert float(hass.states.get("number.solar_surplus_avvio_solare_export").state) == 1234
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
