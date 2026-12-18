from datetime import datetime

import pytest
from conftest import ROME
from solar_core import NightConfig, plan_night_start

NOW = datetime(2026, 11, 23, 21, 0, tzinfo=ROME)


def test_example_from_the_design_doc():
    plan = plan_night_start(NOW, 30, NightConfig())
    assert plan is not None
    assert plan.energy_kwh == pytest.approx(6.0)
    assert plan.duration_h == pytest.approx(6.0 / 2.3)
    assert plan.ready == datetime(2026, 11, 24, 7, 30, tzinfo=ROME)
    assert plan.start.strftime("%H:%M") == "04:23"
    assert not plan.clamped


def test_skipped_on_telework_or_enough_battery():
    assert plan_night_start(NOW, 30, NightConfig(), telework_tomorrow=True) is None
    assert plan_night_start(NOW, 45, NightConfig()) is None
    assert plan_night_start(NOW, 80, NightConfig()) is None


def test_start_in_the_past_is_clamped_to_now():
    plan = plan_night_start(NOW, 5, NightConfig(ready_time="02:00"))
    assert plan is not None and plan.clamped and plan.start == NOW


def test_three_phase_charges_faster():
    one = plan_night_start(NOW, 20, NightConfig())
    three = plan_night_start(NOW, 20, NightConfig(phases=3))
    assert one and three and three.duration_h == pytest.approx(one.duration_h / 3)


def test_ready_time_before_now_rolls_to_tomorrow():
    morning = datetime(2026, 11, 23, 5, 0, tzinfo=ROME)
    plan = plan_night_start(morning, 40, NightConfig(ready_time="07:30"))
    assert plan and plan.ready == datetime(2026, 11, 23, 7, 30, tzinfo=ROME)


# ---------------------------------------------------------------- programmazione settimanale
from solar_core import NightConfig as _NC  # noqa: E402
from solar_core import load_config, next_ready, plan_night  # noqa: E402

FRIDAY = datetime(2026, 11, 27, 21, 0, tzinfo=ROME)
SATURDAY = datetime(2026, 11, 28, 21, 0, tzinfo=ROME)
SUNDAY = datetime(2026, 11, 29, 21, 0, tzinfo=ROME)


def test_default_schedule_is_monday_to_friday():
    assert _NC().days == ["mon", "tue", "wed", "thu", "fri"]


def test_friday_evening_does_not_plan_for_saturday():
    result = plan_night(FRIDAY, 30, _NC())
    assert result.plan is None and result.reason == "not_scheduled" and result.ready is None


def test_sunday_evening_plans_for_monday():
    result = plan_night(SUNDAY, 30, _NC())
    assert result.reason == "planned"
    assert result.ready == datetime(2026, 11, 30, 7, 30, tzinfo=ROME)


def test_saturday_can_be_added_to_the_schedule():
    cfg = _NC(days=["mon", "tue", "wed", "thu", "fri", "sat"])
    result = plan_night(FRIDAY, 30, cfg)
    assert result.reason == "planned"
    assert result.ready == datetime(2026, 11, 28, 7, 30, tzinfo=ROME)


def test_per_day_ready_time_overrides_the_default():
    cfg = _NC(day_ready_time={"tue": "06:00"})
    result = plan_night(NOW, 30, cfg)  # lunedì sera -> martedì
    assert result.ready == datetime(2026, 11, 24, 6, 0, tzinfo=ROME)
    assert result.plan.start.strftime("%H:%M") == "02:53"


def test_telework_skips_only_tomorrow():
    result = plan_night(NOW, 30, _NC(), telework_tomorrow=True)
    assert result.plan is None and result.reason == "telework"
    assert result.ready == datetime(2026, 11, 24, 7, 30, tzinfo=ROME)


def test_telework_does_not_cancel_a_morning_that_is_still_ahead_today():
    early = datetime(2026, 11, 24, 5, 0, tzinfo=ROME)  # martedì 05:00, auto da pronta alle 07:30
    result = plan_night(early, 30, _NC(), telework_tomorrow=True)
    assert result.reason == "planned" and result.ready.day == 24


def test_battery_already_enough_keeps_the_next_ready_time():
    result = plan_night(NOW, 80, _NC())
    assert result.plan is None and result.reason == "battery_ok"
    assert result.ready == datetime(2026, 11, 24, 7, 30, tzinfo=ROME)


def test_no_scheduled_days_means_no_night_charging():
    assert next_ready(NOW, _NC(days=[])) is None
    assert plan_night(NOW, 10, _NC(days=[])).reason == "not_scheduled"


@pytest.mark.parametrize(
    "night",
    [
        {"days": ["mon", "lun"]},
        {"days": ["mon", "mon"]},
        {"day_ready_time": {"xyz": "07:00"}},
        {"day_ready_time": {"fri": "25:00"}},
        {"ready_time": "7"},
    ],
)
def test_invalid_schedule_is_rejected(night):
    with pytest.raises(ValueError):
        load_config({"night": night})


def test_schedule_can_be_configured_from_yaml_data():
    cfg = load_config({"night": {"days": ["tue", "thu"], "day_ready_time": {"thu": "08:15"}}})
    assert cfg.night.days == ["tue", "thu"] and cfg.night.day_ready_time == {"thu": "08:15"}


# ---------------------------------------------------------------- serve l'auto, ferie, sicurezza
from datetime import date  # noqa: E402

from solar_core import day_need, next_morning  # noqa: E402

TUESDAY = date(2026, 11, 24)
SATURDAY_DAY = date(2026, 11, 28)


def test_next_morning_ignores_the_schedule():
    assert next_morning(FRIDAY, _NC()) == datetime(2026, 11, 28, 7, 30, tzinfo=ROME)
    early = datetime(2026, 11, 24, 5, 0, tzinfo=ROME)
    assert next_morning(early, _NC()) == datetime(2026, 11, 24, 7, 30, tzinfo=ROME)


def test_choice_needed_plans_a_day_outside_the_schedule():
    result = plan_night(FRIDAY, 30, _NC(), choice=(SATURDAY_DAY, True))
    assert result.reason == "planned"
    assert result.ready == datetime(2026, 11, 28, 7, 30, tzinfo=ROME)


def test_choice_not_needed_skips_a_scheduled_day():
    result = plan_night(NOW, 30, _NC(), choice=(TUESDAY, False))
    assert result.plan is None and result.reason == "choice"


def test_choice_for_another_day_is_ignored():
    result = plan_night(NOW, 30, _NC(), choice=(date(2026, 11, 25), False))
    assert result.reason == "planned"


def test_choice_wins_over_telework_and_vacation():
    result = plan_night(
        NOW,
        30,
        _NC(),
        telework_tomorrow=True,
        vacation_until=date(2026, 12, 7),
        choice=(TUESDAY, True),
    )
    assert result.reason == "planned"


def test_vacation_skips_days_before_the_return():
    result = plan_night(NOW, 30, _NC(), vacation_until=date(2026, 11, 30))
    assert result.plan is None and result.reason == "vacation"


def test_vacation_return_day_is_a_normal_day():
    sunday = datetime(2026, 11, 29, 21, 0, tzinfo=ROME)
    result = plan_night(sunday, 30, _NC(), vacation_until=date(2026, 11, 30))
    assert result.reason == "planned" and result.ready.day == 30


def test_safety_threshold_charges_even_when_the_car_is_not_needed():
    cfg = _NC(safety_battery_pct=30)
    result = plan_night(FRIDAY, 20, cfg)  # sabato non in programma
    assert result.reason == "safety"
    assert result.ready == datetime(2026, 11, 28, 7, 30, tzinfo=ROME)
    assert result.plan.energy_kwh == pytest.approx(40 * (45 - 20) / 100)


def test_safety_threshold_not_reached_means_no_charge():
    result = plan_night(FRIDAY, 35, _NC(safety_battery_pct=30))
    assert result.plan is None and result.reason == "not_scheduled"


def test_safety_threshold_off_by_default():
    assert plan_night(FRIDAY, 5, _NC()).plan is None


def test_safety_above_minimum_charges_up_to_the_safety_level():
    cfg = _NC(min_battery_pct=20, safety_battery_pct=30)
    result = plan_night(FRIDAY, 25, cfg)
    assert result.reason == "safety"
    assert result.plan.energy_kwh == pytest.approx(40 * (30 - 25) / 100)


def test_day_need_reasons():
    tomorrow = TUESDAY
    assert day_need(TUESDAY, _NC(), tomorrow=tomorrow) == (True, "scheduled")
    assert day_need(SATURDAY_DAY, _NC(), tomorrow=tomorrow) == (False, "not_scheduled")
    assert day_need(TUESDAY, _NC(), tomorrow=tomorrow, telework_tomorrow=True) == (
        False,
        "telework",
    )
    assert day_need(TUESDAY, _NC(), tomorrow=tomorrow, vacation_until=date(2026, 12, 1)) == (
        False,
        "vacation",
    )


@pytest.mark.parametrize("value", [-1, 101])
def test_safety_threshold_is_validated(value):
    with pytest.raises(ValueError):
        load_config({"night": {"safety_battery_pct": value}})
