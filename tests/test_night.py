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
