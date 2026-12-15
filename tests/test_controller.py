from datetime import timedelta

import pytest
from solar_core import CommandKind, Controller, Inputs, Mode, load_config


def make_inputs(t, **overrides):
    base = dict(
        now=t,
        production_w=1400,
        meter_w=900,  # export stimato 900 W (casa ~500 W)
        wallbox_w=0,
        wallbox_connected=True,
        wallbox_charging=False,
        current_setpoint_a=6,
        sun_up=True,
    )
    base.update(overrides)
    return Inputs(**base)


def kinds(decision):
    return [c.kind for c in decision.commands]


def test_solar_start_when_export_above_threshold(t0):
    c = Controller(load_config())
    d = c.evaluate(make_inputs(t0))
    assert d.mode is Mode.SOLAR
    assert kinds(d) == [CommandKind.START]
    assert d.commands[0].current_a == 6


@pytest.mark.parametrize(
    "overrides",
    [
        dict(wallbox_connected=False),
        dict(sun_up=False),
        dict(meter_w=250),  # export 250 W < 300 W
        dict(wallbox_charging=True),
    ],
)
def test_solar_does_not_start(t0, overrides):
    c = Controller(load_config())
    d = c.evaluate(make_inputs(t0, **overrides))
    assert d.mode is Mode.IDLE
    assert CommandKind.START not in kinds(d)


def test_min_remaining_production_blocks_start_only_when_known(t0):
    c = Controller(load_config({"solar": {"min_remaining_production_kwh": 1.0}}))
    assert c.evaluate(make_inputs(t0, remaining_production_kwh=0.5)).mode is Mode.IDLE
    assert c.evaluate(make_inputs(t0, remaining_production_kwh=None)).mode is Mode.SOLAR


def test_boost_to_7a_and_back_to_6a(t0):
    c = Controller(load_config())
    c.evaluate(make_inputs(t0))
    # export dopo l'auto: produzione 3000, casa 300 -> contatore 2700, wallbox 1200 -> export 1500
    d = c.evaluate(
        make_inputs(
            t0 + timedelta(minutes=5),
            production_w=3000,
            meter_w=2700,
            wallbox_w=1200,
            wallbox_charging=True,
            current_setpoint_a=6,
        )
    )
    assert [(k.kind, k.current_a) for k in d.commands] == [(CommandKind.SET_CURRENT, 7)]
    d = c.evaluate(
        make_inputs(
            t0 + timedelta(minutes=10),
            production_w=1500,
            meter_w=1200,
            wallbox_w=1400,
            wallbox_charging=True,
            current_setpoint_a=7,
        )
    )
    assert [(k.kind, k.current_a) for k in d.commands] == [(CommandKind.SET_CURRENT, 6)]


def test_stop_timer_starts_cancels_and_expires(t0):
    c = Controller(load_config())
    c.evaluate(make_inputs(t0))
    # import 1000 W (> 800): produzione 400, contatore 300 -> export 300; wallbox 1200
    bad = dict(production_w=400, meter_w=300, wallbox_w=1200, wallbox_charging=True)
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=5), **bad))
    assert c.stop_timer_active
    assert [e.code for e in d.logs] == ["stop_timer_started"]

    good = dict(production_w=1500, meter_w=1000, wallbox_w=1200, wallbox_charging=True)
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=10), **good))
    assert not c.stop_timer_active
    assert "stop_timer_cancelled" in [e.code for e in d.logs]

    c.evaluate(make_inputs(t0 + timedelta(minutes=15), **bad))
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=15 + 59), **bad))
    assert c.mode is Mode.SOLAR and not d.commands
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=15 + 60), **bad))
    assert d.mode is Mode.IDLE
    assert kinds(d) == [CommandKind.STOP]
    assert [e.code for e in d.logs] == ["stop_timer"]


def test_sunset_stops_solar(t0):
    c = Controller(load_config())
    c.evaluate(make_inputs(t0))
    d = c.evaluate(make_inputs(t0 + timedelta(hours=6), sun_up=False, wallbox_charging=True))
    assert d.mode is Mode.IDLE
    assert kinds(d) == [CommandKind.STOP]


def test_unauthorized_charge_blocked_and_throttled(t0):
    c = Controller(load_config())
    busy = dict(wallbox_charging=True, meter_w=200)
    d = c.evaluate(make_inputs(t0, **busy))
    assert kinds(d) == [CommandKind.STOP]
    assert d.logs[0].code == "unauthorized_charge"
    assert not c.evaluate(make_inputs(t0 + timedelta(minutes=2), **busy)).commands
    assert kinds(c.evaluate(make_inputs(t0 + timedelta(minutes=6), **busy))) == [CommandKind.STOP]


def test_disconnect_stops_session(t0):
    c = Controller(load_config())
    c.evaluate(make_inputs(t0))
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=5), wallbox_connected=False))
    assert d.mode is Mode.IDLE and kinds(d) == [CommandKind.STOP]


def test_disabled_stops_but_manual_survives(t0):
    c = Controller(load_config())
    c.evaluate(make_inputs(t0))
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=5), enabled=False))
    assert d.mode is Mode.IDLE and kinds(d) == [CommandKind.STOP]

    c = Controller(load_config())
    c.enter_manual(make_inputs(t0), 12)
    d = c.evaluate(make_inputs(t0 + timedelta(minutes=5), enabled=False))
    assert d.mode is Mode.MANUAL and not d.commands


def test_manual_mode_blocks_automation_and_exit_stops(t0):
    c = Controller(load_config())
    d = c.enter_manual(make_inputs(t0), 12)
    assert [(k.kind, k.current_a) for k in d.commands] == [(CommandKind.START, 12)]
    assert not c.evaluate(make_inputs(t0 + timedelta(minutes=5), sun_up=False)).commands
    d = c.exit_manual(make_inputs(t0 + timedelta(minutes=10)))
    assert d.mode is Mode.IDLE and kinds(d) == [CommandKind.STOP]


def test_night_start_and_stop_at_target(t0):
    c = Controller(load_config())
    d = c.start_night(make_inputs(t0, car_battery_pct=30))
    assert d.mode is Mode.NIGHT
    assert [(k.kind, k.current_a) for k in d.commands] == [(CommandKind.START, 10)]
    assert not c.evaluate(make_inputs(t0, car_battery_pct=44, wallbox_charging=True)).commands
    d = c.evaluate(make_inputs(t0, car_battery_pct=45, wallbox_charging=True))
    assert d.mode is Mode.IDLE and kinds(d) == [CommandKind.STOP]


def test_night_skipped_when_not_connected_or_manual(t0):
    c = Controller(load_config())
    d = c.start_night(make_inputs(t0, wallbox_connected=False))
    assert d.mode is Mode.IDLE and not d.commands
    c = Controller(load_config())
    c.enter_manual(make_inputs(t0), 10)
    assert c.start_night(make_inputs(t0)).mode is Mode.MANUAL


def test_idle_pause_after_stop(t0):
    c = Controller(load_config({"solar": {"min_idle_after_stop_min": 30}}))
    c.evaluate(make_inputs(t0))
    c.evaluate(make_inputs(t0 + timedelta(minutes=1), sun_up=False))
    assert c.evaluate(make_inputs(t0 + timedelta(minutes=10))).mode is Mode.IDLE
    assert c.evaluate(make_inputs(t0 + timedelta(minutes=40))).mode is Mode.SOLAR


def test_shadow_mode_does_not_block_charging_started_elsewhere(t0):
    c = Controller(load_config())
    d = c.evaluate(make_inputs(t0, wallbox_charging=True, meter_w=200, shadow=True))
    assert not d.commands and not d.logs


def test_reset_returns_to_idle_without_commands(t0):
    c = Controller(load_config())
    c.evaluate(make_inputs(t0))
    d = c.reset(make_inputs(t0 + timedelta(minutes=5)), "start_failed", "Avvio non riuscito")
    assert d.mode is Mode.IDLE and not d.commands
    assert d.logs[0].level == "warning"


def test_restore_keeps_the_session_alive_after_a_restart(t0):
    c = Controller(load_config())
    c.restore(Mode.SOLAR, t0 + timedelta(minutes=30), None)
    d = c.evaluate(make_inputs(t0, wallbox_charging=True, production_w=1500, meter_w=1000,
                               wallbox_w=1200))  # fmt: skip
    assert d.mode is Mode.SOLAR and not any(k.kind is CommandKind.STOP for k in d.commands)


def test_off_mode_stops_charging_started_elsewhere_but_not_every_minute(t0):
    c = Controller(load_config())
    busy = dict(enabled=False, wallbox_charging=True, meter_w=200)
    d = c.evaluate(make_inputs(t0, **busy))
    assert kinds(d) == [CommandKind.STOP] and d.logs[0].code == "disabled"
    assert not c.evaluate(make_inputs(t0 + timedelta(minutes=1), **busy)).commands
    assert kinds(c.evaluate(make_inputs(t0 + timedelta(minutes=6), **busy))) == [CommandKind.STOP]


# ---------------------------------------------------------------- spiegazione dell'avvio
def status(c, inp):
    from solar_core import estimate

    est = estimate(inp.production_w, inp.meter_w, inp.wallbox_w, c.cfg.estimator)
    return c.start_status(inp, est)


def test_start_status_explains_why_it_does_not_start(t0):
    c = Controller(load_config())
    assert status(c, make_inputs(t0))[0] == "ready"
    cat, msg = status(c, make_inputs(t0, meter_w=250))  # export 250 W < 300 W
    assert cat == "export_low" and "250 W" in msg and "300 W" in msg
    assert status(c, make_inputs(t0, wallbox_connected=False))[0] == "not_connected"
    assert status(c, make_inputs(t0, wallbox_charging=True))[0] == "charging"
    assert status(c, make_inputs(t0, sun_up=False))[0] == "night"
    assert status(c, make_inputs(t0, enabled=False))[0] == "off"


def test_start_status_for_forecast_and_pause(t0):
    c = Controller(
        load_config({"solar": {"min_remaining_production_kwh": 1.0, "min_idle_after_stop_min": 30}})
    )
    cat, msg = status(c, make_inputs(t0, remaining_production_kwh=0.4))
    assert cat == "low_forecast" and "0.4 kWh" in msg
    c.evaluate(make_inputs(t0))
    c.evaluate(make_inputs(t0 + timedelta(minutes=1), sun_up=False))
    cat, msg = status(c, make_inputs(t0 + timedelta(minutes=10)))
    assert cat == "pause" and "21 min" in msg


def test_decision_carries_the_start_status_after_the_run(t0):
    c = Controller(load_config())
    d = c.evaluate(make_inputs(t0))
    assert d.mode is Mode.SOLAR and d.start_status[0] == "active"
