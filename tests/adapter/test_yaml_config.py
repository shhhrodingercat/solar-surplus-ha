from __future__ import annotations

import pytest

from custom_components.solar_surplus.yaml_config import (
    ConfigError,
    build_sources,
    load_yaml_config,
    parse_config,
)

from .conftest import EXAMPLES, SOURCES

FALLBACK = build_sources(SOURCES)


def test_example_file_is_valid_and_uses_the_sources_of_the_flow():
    loaded = load_yaml_config(EXAMPLES / "solar_surplus.yaml", FALLBACK)
    assert loaded.sources.meter.entity_id == "sensor.contatore_potenza"
    assert loaded.core.solar.stop_import_w == 800
    assert loaded.driver.poll_active_s == 60


def test_no_file_means_defaults():
    loaded = load_yaml_config("", FALLBACK)
    assert loaded.core.solar.start_export_w == 300 and loaded.driver.evaluate_s == 60
    assert loaded.sources.production.entity_id == "sensor.micro_inverter_power"


def test_empty_file_with_fallback_is_valid():
    assert parse_config(None, FALLBACK).core.solar.boost_export_w == 1200


def test_sources_in_the_file_take_precedence():
    data = {"sources": {"production": "sensor.a", "meter": "sensor.b"}}
    assert parse_config(data, FALLBACK).sources.production.entity_id == "sensor.a"


def test_sources_are_required_without_fallback():
    with pytest.raises(ConfigError):
        parse_config({})
    with pytest.raises(ConfigError):
        load_yaml_config("")


def test_build_sources_defaults_and_scale():
    s = build_sources({"production": "sensor.p", "meter": {"entity_id": "sensor.m", "scale": 1000}})
    assert s.sun == "sun.sun" and s.meter.scale == 1000.0


@pytest.mark.parametrize(
    "data",
    [
        {"production": "sensor.p"},
        {"production": "sensor.p", "meter": "sensor.m", "nope": "x"},
        {"production": {"scale": 1}, "meter": "sensor.m"},
        "x",
    ],
)
def test_build_sources_errors(data):
    with pytest.raises(ConfigError):
        build_sources(data)


@pytest.mark.parametrize(
    "data",
    [
        "testo",
        {"nope": 1},
        {"solar": {"stop_import_w": 0}},
        {"driver": {"poll_idle_s": 1}},
        {"driver": {"unknown": 1}},
    ],
)
def test_invalid_configuration(data):
    with pytest.raises(ConfigError):
        parse_config(data, FALLBACK)


def test_missing_file_is_an_error_when_a_path_is_given(tmp_path):
    with pytest.raises(ConfigError):
        load_yaml_config(tmp_path / "x.yaml", FALLBACK)


@pytest.mark.parametrize(
    ("profile", "sources"),
    [
        ("house_signed", {"meter": "sensor.m"}),
        ("grid_signed", {"meter": "sensor.m", "invert_sign": True}),
        ("load_gross", {"production": "sensor.p", "meter": "sensor.m"}),
        ("export_import", {"export": "sensor.e", "import": "sensor.i"}),
    ],
)
def test_each_profile_needs_only_its_own_sensors(profile, sources):
    loaded = parse_config({"sources": {"profile": profile, **sources}})
    assert loaded.sources.profile == profile
    assert loaded.core.estimator.profile == profile


@pytest.mark.parametrize(
    "sources",
    [
        {"profile": "house_signed"},
        {"profile": "export_import", "export": "sensor.e"},
        {"profile": "boh", "meter": "sensor.m"},
        {"profile": "grid_signed", "meter": "sensor.m", "invert_sign": "si"},
    ],
)
def test_profile_requirements_are_enforced(sources):
    with pytest.raises(ConfigError):
        build_sources(sources)


def test_yaml_estimator_section_can_override_the_chosen_profile():
    loaded = parse_config({"estimator": {"min_load_w": 150}}, FALLBACK)
    assert loaded.core.estimator.min_load_w == 150
    assert loaded.core.estimator.profile == "net_abs"
