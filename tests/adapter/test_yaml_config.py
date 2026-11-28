from __future__ import annotations

import pytest

from custom_components.solar_surplus.yaml_config import ConfigError, load_yaml_config, parse_config

from .conftest import EXAMPLES


def test_example_file_is_valid():
    loaded = load_yaml_config(EXAMPLES / "solar_surplus.yaml")
    assert loaded.sources.meter.entity_id == "sensor.contatore_potenza"
    assert loaded.sources.meter.scale is None
    assert loaded.core.solar.stop_import_w == 800
    assert loaded.driver.poll_active_s == 60


MINIMAL = {"sources": {"production": "sensor.p", "meter": "sensor.m"}}


def test_minimal_configuration_uses_defaults():
    loaded = parse_config(MINIMAL)
    assert loaded.sources.sun == "sun.sun" and loaded.core.solar.start_export_w == 300


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"sources": {"production": "sensor.p"}},
        {**MINIMAL, "nope": 1},
        {"sources": {**MINIMAL["sources"], "nope": "x"}},
        {"sources": {"production": {"scale": 1}, "meter": "sensor.m"}},
        {**MINIMAL, "solar": {"stop_import_w": 0}},
        {**MINIMAL, "driver": {"poll_idle_s": 1}},
        {**MINIMAL, "driver": {"unknown": 1}},
    ],
)
def test_invalid_configuration(data):
    with pytest.raises(ConfigError):
        parse_config(data)


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_yaml_config(tmp_path / "x.yaml")
