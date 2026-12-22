from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest
import yaml
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.solar_surplus.core import DAYS, Mode

from .conftest import EXAMPLES, FakeDriver, make_state, set_sources

ENTITY_RE = re.compile(
    r"^(sensor|binary_sensor|number|switch|select|button|time|date)\.[a-z0-9_]+$"
)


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


def monday_evening(hass):
    """Lunedì 23/11/2026 alle 21:00 nel fuso di Home Assistant (test notte deterministici)."""
    tz = dt_util.get_time_zone(hass.config.time_zone)
    return datetime(2026, 11, 23, 21, 0, tzinfo=tz)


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
    mgr._now = lambda: monday_evening(hass)
    for day in DAYS:
        await mgr.async_set_day_enabled(day, True)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    # arriva sera: si ferma la sessione solare e si pianifica la notte
    set_sources(hass, production="0", meter="0.1", sun="below_horizon", battery="30")
    await mgr.async_evaluate()
    FakeDriver.calls.clear()
    await mgr._night_plan(mgr._now())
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
    assert hass.states.get("binary_sensor.solar_surplus_domani_telelavoro").state == "on"
    assert manager_of(integration).telework_tomorrow


async def test_night_skipped_when_telework(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    mgr.telework_tomorrow = True
    await mgr._night_plan(mgr._now())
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


async def _setup_with_sources(hass, sources):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.solar_surplus.const import DOMAIN

    from .conftest import entry_data

    data = entry_data()
    data["sources"] = sources
    entry = MockConfigEntry(domain=DOMAIN, data=data, unique_id="dev123")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_signed_grid_meter_profile(hass, fake_driver):
    set_sources(hass)
    hass.states.async_set("sensor.rete", "-1.0", {"unit_of_measurement": "kW"})  # esporta 1 kW
    entry = await _setup_with_sources(hass, {"profile": "grid_signed", "meter": "sensor.rete"})
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "solar"
    assert float(hass.states.get("sensor.solar_surplus_export_al_punto_di_consegna").state) == 1000
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_export_import_pair_profile(hass, fake_driver):
    set_sources(hass)
    hass.states.async_set("sensor.exp", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.imp", "800", {"unit_of_measurement": "W"})
    sources = {"profile": "export_import", "export": "sensor.exp", "import": "sensor.imp"}
    entry = await _setup_with_sources(hass, sources)
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "idle"
    assert float(hass.states.get("sensor.solar_surplus_import_al_punto_di_consegna").state) == 800
    hass.states.async_set("sensor.exp", "900", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.imp", "0", {"unit_of_measurement": "W"})
    await entry.runtime_data.async_evaluate()
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "solar"
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_missing_sensor_of_the_chosen_profile_is_reported(hass, fake_driver):
    set_sources(hass)
    sources = {"profile": "export_import", "export": "sensor.manca1", "import": "sensor.manca2"}
    entry = await _setup_with_sources(hass, sources)
    problem = hass.states.get("binary_sensor.solar_surplus_problema")
    assert problem.state == "on" and "export" in problem.attributes["dettaglio"]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_default_weekly_schedule_is_monday_to_friday(hass, integration):
    expected = {
        "il_lunedi": "on", "il_martedi": "on", "il_mercoledi": "on", "il_giovedi": "on",
        "il_venerdi": "on", "il_sabato": "off", "la_domenica": "off",
    }  # fmt: skip
    for day, state in expected.items():
        assert hass.states.get(f"switch.solar_surplus_auto_pronta_{day}").state == state
    assert hass.states.get("time.solar_surplus_ora_auto_pronta_il_lunedi").state == "07:30:00"


async def test_schedule_edits_are_applied_and_survive_a_reload(hass, integration):
    mgr = manager_of(integration)
    await call(hass, "switch", "turn_on", "switch.solar_surplus_auto_pronta_il_sabato")
    await call(hass, "switch", "turn_off", "switch.solar_surplus_auto_pronta_il_lunedi")
    await call(
        hass, "time", "set_value", "time.solar_surplus_ora_auto_pronta_il_martedi", time="06:15:00"
    )
    assert mgr.cfg.night.days == ["tue", "wed", "thu", "fri", "sat"]
    assert mgr.cfg.night.day_ready_time == {"tue": "06:15"}
    await hass.config_entries.async_reload(integration.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.solar_surplus_auto_pronta_il_sabato").state == "on"
    assert hass.states.get("switch.solar_surplus_auto_pronta_il_lunedi").state == "off"
    assert hass.states.get("time.solar_surplus_ora_auto_pronta_il_martedi").state == "06:15:00"


async def test_default_time_applies_to_days_without_their_own(hass, integration):
    await call(
        hass, "time", "set_value", "time.solar_surplus_ora_predefinita_auto_pronta", time="08:00:00"
    )
    assert hass.states.get("time.solar_surplus_ora_auto_pronta_il_giovedi").state == "08:00:00"


async def test_reset_restores_the_schedule(hass, integration):
    await call(
        hass, "switch", "turn_on", "switch.solar_surplus_auto_pronta_la_domenica"
    ) if False else None
    await call(hass, "switch", "turn_on", "switch.solar_surplus_auto_pronta_la_domenica")
    await call(hass, "button", "press", "button.solar_surplus_ripristina_impostazioni_da_yaml")
    assert hass.states.get("switch.solar_surplus_auto_pronta_la_domenica").state == "off"


async def test_unscheduled_tomorrow_means_no_night_charging(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    for day in DAYS:
        await mgr.async_set_day_enabled(day, False)
    await mgr._night_plan(mgr._now())
    assert mgr.night_plan_start is None
    assert "non è un giorno in programma" in mgr.log[0]["message"]
    assert hass.states.get("sensor.solar_surplus_prossima_auto_pronta").state == "unknown"


async def test_next_ready_sensor_follows_the_schedule(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    for day in DAYS:
        await mgr.async_set_day_enabled(day, True)
        await mgr.async_set_day_time(day, "06:00")
    assert mgr.next_ready_time is not None and mgr.next_ready_time.strftime("%H:%M") == "06:00"
    assert hass.states.get("sensor.solar_surplus_prossima_auto_pronta").state != "unknown"


async def test_manual_commands_are_visible_and_complete(hass, integration):
    registry = er.async_get(hass)
    select = hass.states.get("select.solar_surplus_modo_di_controllo")
    assert select.attributes["options"] == ["Automatico", "Manuale", "Spento"]
    assert select.state == "Automatico"
    slider = hass.states.get("number.solar_surplus_corrente_manuale")
    assert slider.attributes["mode"] == "slider"
    assert slider.attributes["min"] == 6 and slider.attributes["max"] == 16
    for entity_id in (
        "select.solar_surplus_modo_di_controllo",
        "number.solar_surplus_corrente_manuale",
        "button.solar_surplus_avvia_ricarica",
        "button.solar_surplus_ferma_ricarica",
    ):
        assert registry.async_get(entity_id).entity_category is None  # tra i controlli principali


async def test_start_and_stop_buttons(hass, integration):
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    FakeDriver.calls.clear()
    await call(hass, "number", "set_value", "number.solar_surplus_corrente_manuale", value=13)
    await call(hass, "button", "press", "button.solar_surplus_avvia_ricarica")
    assert ("start", 13) in FakeDriver.calls
    assert hass.states.get("select.solar_surplus_modo_di_controllo").state == "Manuale"
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "manual"
    await call(hass, "number", "set_value", "number.solar_surplus_corrente_manuale", value=8)
    assert ("set_current", 8) in FakeDriver.calls  # il cursore agisce subito
    await call(hass, "button", "press", "button.solar_surplus_ferma_ricarica")
    assert ("stop",) in FakeDriver.calls
    assert hass.states.get("select.solar_surplus_modo_di_controllo").state == "Spento"
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "idle"


async def test_off_mode_keeps_the_automation_paused_until_automatic(hass, integration):
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    await call(hass, "select", "select_option", "select.solar_surplus_modo_di_controllo",
               option="Spento")  # fmt: skip
    FakeDriver.calls.clear()
    await manager_of(integration).async_evaluate()  # c'è surplus, ma è spento
    assert FakeDriver.calls == []
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "idle"
    await call(hass, "select", "select_option", "select.solar_surplus_modo_di_controllo",
               option="Automatico")  # fmt: skip
    assert ("start", 6) in FakeDriver.calls


async def test_start_button_in_dry_run_only_logs(hass, integration):
    await call(hass, "button", "press", "button.solar_surplus_avvia_ricarica")
    assert FakeDriver.calls == []
    assert "[DRY-RUN]" in hass.states.get("sensor.solar_surplus_ultima_decisione").state or (
        "Modo di controllo" in hass.states.get("sensor.solar_surplus_ultima_decisione").state
    )
    assert hass.states.get("select.solar_surplus_modo_di_controllo").state == "Manuale"


async def test_offline_inverter_at_night_is_not_a_problem(hass, integration):
    mgr = manager_of(integration)
    hass.states.async_set("sensor.micro_inverter_power", "unavailable")
    hass.states.async_set("sun.sun", "below_horizon")
    await mgr.async_evaluate()
    assert hass.states.get("binary_sensor.solar_surplus_problema").state == "off"
    assert float(hass.states.get("sensor.solar_surplus_surplus_lordo").state) == 0
    # di giorno invece lo stesso sensore è un problema vero
    hass.states.async_set("sun.sun", "above_horizon")
    await mgr.async_evaluate()
    problem = hass.states.get("binary_sensor.solar_surplus_problema")
    assert problem.state == "on" and "produzione" in problem.attributes["dettaglio"]


async def test_night_charging_still_starts_with_the_inverter_offline(hass, integration):
    mgr = manager_of(integration)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    set_sources(hass, production="0", meter="0.1", sun="below_horizon", battery="30")
    await mgr.async_evaluate()
    hass.states.async_set("sensor.micro_inverter_power", "unavailable")
    FakeDriver.calls.clear()
    await mgr._night_start(dt_util.utcnow())
    assert mgr.controller.mode is Mode.NIGHT and ("start", 10) in FakeDriver.calls


async def test_start_status_sensor_and_log_explain_a_missing_start(hass, integration):
    mgr = manager_of(integration)
    mgr.controller.restore(Mode.IDLE, None, None)  # la fixture parte già con una sessione virtuale
    set_sources(hass, production="400", meter="0.25")  # export reale 250 W < 300 W
    await mgr.async_evaluate()
    sensor = hass.states.get("sensor.solar_surplus_stato_avvio_solare")
    assert "250 W" in sensor.state and sensor.attributes["categoria"] == "export_low"
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "idle"
    assert "solar_waiting" in [e["code"] for e in mgr.log]
    waiting = [e for e in mgr.log if e["code"] == "solar_waiting"]
    await mgr.async_evaluate()  # stessa categoria: niente righe di registro in più
    assert [e for e in mgr.log if e["code"] == "solar_waiting"] == waiting
    set_sources(hass, production="1400", meter="0.9")
    await mgr.async_evaluate()
    assert hass.states.get("sensor.solar_surplus_modalita_attiva").state == "solar"
    assert (
        hass.states.get("sensor.solar_surplus_stato_avvio_solare").attributes["categoria"]
        == "active"
    )


# ---------------------------------------------------------------- serve l'auto, ferie, sicurezza


async def planned_monday(hass, integration, battery="30"):
    """Lunedì sera, batteria al 30%: pianificazione per martedì (in programma)."""
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    set_sources(hass, production="0", meter="0.1", sun="below_horizon", battery=battery)
    await mgr._night_plan(mgr._now())
    return mgr


async def test_need_tomorrow_switch_follows_the_schedule(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    mgr._notify()
    await hass.async_block_till_done()
    state = hass.states.get("switch.solar_surplus_domani_serve_l_auto")
    assert state.state == "on"
    assert state.attributes["giorno"] == "2026-11-24"
    assert state.attributes["motivo"] == "giorno in programma"


async def test_not_needed_tomorrow_skips_the_night(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_domani_serve_l_auto")
    await mgr._night_plan(mgr._now())
    assert mgr.night_plan_start is None
    assert "domani l'auto non serve" in mgr.log[0]["message"]
    assert hass.states.get("switch.solar_surplus_domani_serve_l_auto").attributes["motivo"] == (
        "scelta a mano"
    )


async def test_needed_on_a_day_outside_the_schedule(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await mgr.async_set_day_enabled("tue", False)
    assert hass.states.get("switch.solar_surplus_domani_serve_l_auto").state == "off"
    await call(hass, "switch", "turn_on", "switch.solar_surplus_domani_serve_l_auto")
    await planned_monday(hass, integration)
    assert mgr.night_plan_start is not None


async def test_changing_idea_after_the_plan_replans(hass, integration):
    mgr = await planned_monday(hass, integration)
    assert mgr.night_plan_start is not None
    await call(hass, "switch", "turn_off", "switch.solar_surplus_domani_serve_l_auto")
    assert mgr.night_plan_start is None
    assert "(ricalcolata)" in mgr.log[0]["message"]
    await call(hass, "switch", "turn_on", "switch.solar_surplus_domani_serve_l_auto")
    assert mgr.night_plan_start is not None


async def test_skip_after_the_plan_cancels_it(hass, integration):
    mgr = await planned_monday(hass, integration)
    await call(hass, "switch", "turn_on", "switch.solar_surplus_salta_la_notte_di_stasera")
    assert mgr.night_plan_start is None
    assert hass.states.get("switch.solar_surplus_salta_la_notte_di_stasera").state == "off"


async def test_no_replan_once_the_night_session_started(hass, integration):
    mgr = await planned_monday(hass, integration)
    mgr.controller.restore(Mode.NIGHT, None, None)
    planned = mgr.night_plan_start
    await call(hass, "switch", "turn_off", "switch.solar_surplus_domani_serve_l_auto")
    assert mgr.night_plan_start == planned


async def test_no_replan_before_the_evening_plan(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await call(hass, "switch", "turn_on", "switch.solar_surplus_salta_la_notte_di_stasera")
    assert mgr.skip_night  # resta per la pianificazione delle 21:00
    assert mgr.night_decided_until is None


async def test_vacation_until_the_return_day(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await call(
        hass, "date", "set_value", "date.solar_surplus_rientro_dalle_ferie", date="2026-11-30"
    )
    await call(hass, "switch", "turn_on", "switch.solar_surplus_in_ferie")
    assert hass.states.get("switch.solar_surplus_domani_serve_l_auto").state == "off"
    await planned_monday(hass, integration)
    assert mgr.night_plan_start is None
    assert "in ferie" in mgr.log[0]["message"]
    # il giorno del rientro le ferie si chiudono da sole
    tz = dt_util.get_time_zone(hass.config.time_zone)
    mgr._now = lambda: datetime(2026, 11, 30, 0, 0, 5, tzinfo=tz)
    await mgr._daily_housekeeping(mgr._now())
    assert hass.states.get("switch.solar_surplus_in_ferie").state == "off"


async def test_choice_expires_after_its_day(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_domani_serve_l_auto")
    tz = dt_util.get_time_zone(hass.config.time_zone)
    mgr._now = lambda: datetime(2026, 11, 25, 0, 0, 5, tzinfo=tz)
    await mgr._daily_housekeeping(mgr._now())
    assert mgr.need_choice is None
    assert hass.states.get("switch.solar_surplus_domani_serve_l_auto").state == "on"


async def test_safety_threshold_charges_on_a_free_day(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await call(hass, "number", "set_value", "number.solar_surplus_batteria_di_sicurezza", value=30)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_domani_serve_l_auto")
    await planned_monday(hass, integration, battery="20")
    assert mgr.night_plan_start is not None
    assert "soglia di sicurezza" in mgr.log[0]["message"]
    await planned_monday(hass, integration, battery="35")
    assert mgr.night_plan_start is None


async def test_choice_matters_between_safety_and_minimum(hass, integration):
    await call(hass, "number", "set_value", "number.solar_surplus_batteria_di_sicurezza", value=30)
    for battery, expected in (("35", "on"), ("20", "off"), ("60", "off")):
        set_sources(hass, battery=battery)
        manager_of(integration)._notify()
        await hass.async_block_till_done()
        state = hass.states.get("binary_sensor.solar_surplus_scelta_per_domani_decisiva")
        assert state.state == expected, battery


async def test_vacation_and_choice_survive_a_reload(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    await call(
        hass, "date", "set_value", "date.solar_surplus_rientro_dalle_ferie", date="2026-12-07"
    )
    await call(hass, "switch", "turn_on", "switch.solar_surplus_in_ferie")
    await call(hass, "switch", "turn_off", "switch.solar_surplus_domani_serve_l_auto")
    await hass.config_entries.async_reload(integration.entry_id)
    await hass.async_block_till_done()
    mgr = manager_of(integration)
    assert mgr.vacation and str(mgr.vacation_return) == "2026-12-07"
    assert mgr.need_choice is not None and mgr.need_choice[1] is False


async def test_car_back_after_the_evening_plan_gets_charged(hass, integration):
    # alle 21:00 l'auto è fuori: la batteria letta è quella della partenza, sufficiente
    FakeDriver.state = make_state(connected=False)
    await manager_of(integration)._poll()
    mgr = await planned_monday(hass, integration, battery="80")
    assert mgr.night_plan_start is None
    # rientra alle 22: arriva la batteria vera, poi si collega
    set_sources(hass, production="0", meter="0.1", sun="below_horizon", battery="25")
    await hass.async_block_till_done()
    assert mgr.night_plan_start is None  # non ancora collegata
    FakeDriver.state = make_state(connected=True)
    await mgr._poll()
    assert mgr.night_plan_start is not None
    assert "(ricalcolata)" in [e["message"] for e in mgr.log if e["code"] == "night_planned"][0]


async def test_battery_update_after_plugging_in_replans(hass, integration):
    mgr = await planned_monday(hass, integration, battery="80")
    assert mgr.night_plan_start is None
    set_sources(hass, production="0", meter="0.1", sun="below_horizon", battery="20")
    await hass.async_block_till_done()
    assert mgr.night_plan_start is not None


async def test_battery_updates_before_the_evening_plan_do_nothing(hass, integration):
    mgr = manager_of(integration)
    mgr._now = lambda: monday_evening(hass)
    set_sources(hass, battery="20")
    await hass.async_block_till_done()
    assert mgr.night_plan_start is None and mgr.night_decided_until is None


async def test_stop_fallback_is_written_in_the_log(hass, integration):
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    FakeDriver.stop_note = "Stop rifiutato da Tuya: wallbox riavviata per interrompere la ricarica"
    await call(hass, "button", "press", "button.solar_surplus_ferma_ricarica")
    assert ("stop",) in FakeDriver.calls
    log = manager_of(integration).log
    assert any(e["code"] == "stop_fallback" and e["message"] == FakeDriver.stop_note for e in log)


async def test_stop_is_not_repeated_until_the_wallbox_reports_again(hass, integration):
    """19/12: offline, lo shadow diceva «in carica» e ogni stop la faceva ricadere."""
    mgr = manager_of(integration)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    await call(hass, "select", "select_option", "select.solar_surplus_modo_di_controllo",
               option="Spento")  # fmt: skip
    old = dt_util.utcnow() - timedelta(minutes=30)
    FakeDriver.state = make_state(work_state=300, charging=True, power_w=2000, reported_at=old)
    mgr.wallbox = FakeDriver.state
    mgr._last_stop_sent = None  # lo stop di «Spento» non conta qui
    FakeDriver.calls.clear()
    await mgr.async_evaluate()
    assert FakeDriver.calls == [("stop",)]

    mgr.controller._unauthorized_until = None  # passati i 5 minuti
    await mgr.async_evaluate()
    assert FakeDriver.calls == [("stop",)]  # nessun dato nuovo: niente secondo stop
    assert any(e["code"] == "stop_held" for e in mgr.log)

    mgr.wallbox = FakeDriver.state = make_state(
        work_state=300, charging=True, power_w=2000, reported_at=dt_util.utcnow()
    )
    mgr.controller._unauthorized_until = None
    await mgr.async_evaluate()
    assert FakeDriver.calls == [("stop",), ("stop",)]  # dati nuovi: si riprova


async def test_held_stop_is_retried_after_15_minutes_and_on_explicit_off(hass, integration):
    mgr = manager_of(integration)
    await call(hass, "switch", "turn_off", "switch.solar_surplus_dry_run")
    await call(hass, "select", "select_option", "select.solar_surplus_modo_di_controllo",
               option="Spento")  # fmt: skip
    old = dt_util.utcnow() - timedelta(hours=1)
    mgr.wallbox = FakeDriver.state = make_state(
        work_state=300, charging=True, power_w=2000, reported_at=old
    )
    mgr._last_stop_sent = dt_util.utcnow()
    mgr.controller._unauthorized_until = None
    FakeDriver.calls.clear()
    await mgr.async_evaluate()
    assert FakeDriver.calls == []  # trattenuto

    mgr._last_stop_sent = dt_util.utcnow() - timedelta(minutes=16)
    mgr.controller._unauthorized_until = None
    await mgr.async_evaluate()
    assert FakeDriver.calls == [("stop",)]  # dopo 15 minuti si riprova

    FakeDriver.calls.clear()
    mgr.controller._unauthorized_until = None
    await call(hass, "select", "select_option", "select.solar_surplus_modo_di_controllo",
               option="Spento")  # fmt: skip
    assert ("stop",) in FakeDriver.calls  # scelta esplicita: parte subito
