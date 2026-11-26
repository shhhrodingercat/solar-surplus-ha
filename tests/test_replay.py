import csv

import pytest
from solar_core import ReplayConfig, format_report, load_config, load_history, run_replay

ROWS = [
    ("sensor.micro_inverter_power", "0", "2026-11-23T06:00:00.000Z"),
    ("sensor.micro_inverter_power", "2000", "2026-11-23T08:00:00.000Z"),
    ("sensor.micro_inverter_power", "0", "2026-11-23T14:00:00.000Z"),
    ("sensor.micro_inverter_power", "0", "2026-11-23T16:30:00.000Z"),
    ("sensor.contatore_potenza", "0.12", "2026-11-23T06:00:00.000Z"),
    ("sensor.contatore_potenza", "0.9", "2026-11-23T08:00:00.000Z"),
    ("sensor.contatore_potenza", "0.12", "2026-11-23T14:00:00.000Z"),
    ("sensor.contatore_potenza", "0.12", "2026-11-23T16:30:00.000Z"),
    ("sensor.contatore_potenza", "unavailable", "2026-11-23T16:31:00.000Z"),
]


@pytest.fixture
def csv_path(tmp_path):
    path = tmp_path / "day.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["entity_id", "state", "last_changed"])
        writer.writerows(ROWS)
    return path


def test_load_history_skips_non_numeric_states(csv_path):
    series = load_history([csv_path])
    assert len(series["sensor.contatore_potenza"]) == 4
    assert len(series["sensor.micro_inverter_power"]) == 4


def test_full_day_session_starts_and_stops_with_timer(csv_path):
    result = run_replay(load_history([csv_path]), load_config(), ReplayConfig(wallbox_entity=None))
    codes = [e.code for e in result.logs]
    assert codes[0] == "solar_started"
    assert "stop_timer_started" in codes and "stop_timer" in codes
    assert result.kpis["starts"] == 1 and result.kpis["sessions"] == 1
    assert 7 < result.kpis["car_energy_kwh"] < 9
    assert result.actual_kpis is None
    assert "SIMULAZIONE" in format_report(result)


def test_higher_start_threshold_prevents_the_session(csv_path):
    cfg = load_config({"solar": {"start_export_w": 1000}})
    result = run_replay(load_history([csv_path]), cfg, ReplayConfig(wallbox_entity=None))
    assert result.kpis["sessions"] == 0 and result.kpis["car_energy_kwh"] == 0


def test_connected_window_limits_the_session(csv_path):
    rcfg = ReplayConfig(wallbox_entity=None, connected=["12:00-13:00"])
    result = run_replay(load_history([csv_path]), load_config(), rcfg)
    first = next(e for e in result.logs if e.code == "solar_started")
    assert first.time.astimezone(rcfg_tz(rcfg)).strftime("%H:%M") == "12:00"


def rcfg_tz(rcfg):
    from zoneinfo import ZoneInfo

    return ZoneInfo(rcfg.timezone)


def test_missing_entity_is_reported(csv_path):
    series = load_history([csv_path])
    del series["sensor.contatore_potenza"]
    with pytest.raises(ValueError, match="contatore_potenza"):
        run_replay(series, load_config())
