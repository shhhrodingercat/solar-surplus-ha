import pytest
from solar_core import EstimatorConfig, estimate, legacy_estimate

CFG = EstimatorConfig()


def test_night_is_import_and_load_equals_meter():
    e = estimate(0, 108, 0, CFG)
    assert e.sign == "night"
    assert e.house_load_w == 108
    assert e.gross_surplus_w == 0
    assert e.import_w == pytest.approx(108)


def test_sunny_low_load_is_export():
    # 21/11 ore 11: produzione 1378 W, contatore 1105 W -> casa a ~273 W, export 1105 W
    e = estimate(1378, 1105, 0, CFG)
    assert e.sign == "export"
    assert e.house_load_w == pytest.approx(273)
    assert e.export_w == pytest.approx(1105)
    assert e.ambiguous


def test_car_on_line_b_reduces_export_and_creates_import():
    # 23/11 ore 11: la wallbox a 1200 W supera l'export di 840 W -> import 360 W
    e = estimate(1401, 840, 1200, CFG)
    assert e.export_w == 0
    assert e.import_w == pytest.approx(360)
    assert e.gross_surplus_w == pytest.approx(840)


def test_reading_above_production_minus_floor_means_import():
    # P=299, r=234: con export il consumo sarebbe 65 W, sotto il minimo -> import, casa a 533 W
    e = estimate(299, 234, 0, CFG)
    assert e.sign == "import"
    assert e.house_load_w == pytest.approx(533)
    assert e.import_w == pytest.approx(234)
    assert e.gross_surplus_w == 0
    assert not e.ambiguous


def test_reading_larger_than_production_is_always_import():
    e = estimate(612, 867, 0, CFG)
    assert e.sign == "import"
    assert e.import_w == pytest.approx(867)


def test_negative_inputs_are_clamped():
    e = estimate(-5, -50, -10, CFG)
    assert e.sign == "night"
    assert e.house_load_w == 50
    assert e.export_w == 0


def test_legacy_estimate_confuses_load_with_export():
    # 21/11 ore 12:19: un carico da ~1,2 kW fa scendere il contatore a 82 W.
    # Il vecchio template segnala 1329 W di export mentre l'export reale è ~82 W.
    legacy_export, legacy_import = legacy_estimate(1411, 82, 0)
    assert legacy_export == pytest.approx(1329)
    assert legacy_import == 0
    assert estimate(1411, 82, 0, CFG).export_w == pytest.approx(82)


def test_custom_floor_changes_decision():
    strict = EstimatorConfig(min_load_w=400)
    assert estimate(1000, 700, 0, strict).sign == "import"
    assert estimate(1000, 700, 0, CFG).sign == "export"
