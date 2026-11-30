import pytest
from conftest import ROME  # noqa: F401
from solar_core import (
    Controller,
    EstimatorConfig,
    Inputs,
    Mode,
    estimate,
    load_config,
)


def cfg(profile, **kw):
    return EstimatorConfig(profile=profile, **kw)


def test_house_signed_import_positive_by_default():
    e = estimate(0, -900, 0, cfg("house_signed"))  # -900 = si esporta 900 W
    assert e.export_w == 900 and e.gross_surplus_w == 900 and e.sign == "measured"
    e = estimate(0, -900, 1200, cfg("house_signed"))  # la wallbox è su un'altra linea
    assert e.export_w == 0 and e.import_w == pytest.approx(300)


def test_house_signed_inverted_sign():
    e = estimate(0, 900, 0, cfg("house_signed", invert_sign=True))
    assert e.export_w == 900


def test_house_signed_reports_house_load_when_production_is_known():
    e = estimate(1400, -900, 0, cfg("house_signed"))
    assert e.house_load_w == pytest.approx(500)


def test_grid_signed_includes_the_wallbox_in_the_measure():
    # esporto 300 W al contatore mentre l'auto assorbe 1200 W: il surplus lordo è 1500 W
    e = estimate(0, -300, 1200, cfg("grid_signed"))
    assert e.export_w == 300 and e.import_w == 0 and e.gross_surplus_w == pytest.approx(1500)
    # importo 500 W con l'auto a 1200 W: alla casa restano 700 W di surplus
    e = estimate(0, 500, 1200, cfg("grid_signed"))
    assert e.import_w == 500 and e.gross_surplus_w == pytest.approx(700)


def test_grid_signed_without_wallbox_is_just_the_meter():
    e = estimate(0, -800, 0, cfg("grid_signed"))
    assert e.export_w == 800 and e.gross_surplus_w == 800


def test_load_gross_without_wallbox_in_the_load():
    e = estimate(2000, 600, 0, cfg("load_gross"))
    assert e.gross_surplus_w == 1400 and e.export_w == 1400
    e = estimate(2000, 600, 1200, cfg("load_gross"))
    assert e.export_w == 200 and e.import_w == 0


def test_load_gross_with_the_wallbox_in_the_load():
    # il consumo misurato (1800 W) comprende l'auto (1200 W)
    e = estimate(2000, 1800, 1200, cfg("load_gross", consumption_includes_wallbox=True))
    assert e.export_w == 200 and e.gross_surplus_w == pytest.approx(1400)


def test_export_import_pair():
    e = estimate(0, 0, 1200, cfg("export_import"), export_w=0, import_w=600)
    assert e.import_w == 600 and e.gross_surplus_w == pytest.approx(600)
    e = estimate(0, 0, 0, cfg("export_import"), export_w=900, import_w=0)
    assert e.export_w == 900 and e.gross_surplus_w == 900


def test_net_abs_is_the_default_profile():
    assert EstimatorConfig().profile == "net_abs"


def test_unknown_profile_is_rejected():
    with pytest.raises(ValueError):
        load_config({"estimator": {"profile": "boh"}})


def test_controller_starts_with_a_signed_meter(t0):
    c = Controller(load_config({"estimator": {"profile": "grid_signed"}}))
    inp = Inputs(
        now=t0, wallbox_w=0, wallbox_connected=True, wallbox_charging=False,
        current_setpoint_a=6, sun_up=True, meter_w=-1000,
    )  # fmt: skip
    d = c.evaluate(inp)
    assert d.mode is Mode.SOLAR


def test_controller_uses_the_export_and_import_sensors(t0):
    c = Controller(load_config({"estimator": {"profile": "export_import"}}))
    inp = Inputs(
        now=t0, wallbox_w=0, wallbox_connected=True, wallbox_charging=False,
        current_setpoint_a=6, sun_up=True, grid_export_w=500,
    )  # fmt: skip
    assert c.evaluate(inp).mode is Mode.SOLAR
