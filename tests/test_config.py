import pytest
from solar_core import load_config


def test_defaults_match_current_installation():
    cfg = load_config()
    assert cfg.solar.start_export_w == 300
    assert cfg.solar.stop_import_w == 800
    assert cfg.solar.boost_export_w == 1200
    assert cfg.solar.stop_delay_min == 60
    assert cfg.wallbox.watts_per_amp == 200


def test_override_nested_values():
    cfg = load_config({"solar": {"start_export_w": 500}, "night": {"phases": 3}})
    assert cfg.solar.start_export_w == 500
    assert cfg.night.phases == 3


@pytest.mark.parametrize(
    "data",
    [
        {"solar": {"nope": 1}},
        {"nope": {}},
        {"solar": 3},
        {"solar": {"stop_import_w": 0}},
        {"solar": {"base_current_a": 8, "boost_current_a": 7}},
        {"night": {"phases": 2}},
        {"night": {"current_a": 20}},
    ],
)
def test_invalid_configuration_is_rejected(data):
    with pytest.raises(ValueError):
        load_config(data)
