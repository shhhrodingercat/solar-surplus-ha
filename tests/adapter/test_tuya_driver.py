from __future__ import annotations

import json

import pytest

from custom_components.solar_surplus.core import WallboxConfig
from custom_components.solar_surplus.drivers import CannotConnect
from custom_components.solar_surplus.drivers import tuya as tuya_module
from custom_components.solar_surplus.drivers.tuya import TuyaWallbox, parse_properties


def payload(work_state=300, power=12, current=6, do_charge=True):
    props = [
        {"code": "x_work_state", "value": work_state},
        {"code": "x_work_st_debug", "value": "Charging"},
        {"code": "x_charge_current", "value": current},
        {"code": "x_do_charge", "value": do_charge},
        {"code": "x_metrics", "value": json.dumps({"L1": [2305, 52, 0], "p": power})},
    ]
    return {"success": True, "result": {"properties": props}}


def test_parse_charging_state():
    s = parse_properties(payload())
    assert s.charging and s.connected and s.power_w == 1200
    assert s.voltage_v == 230.5 and s.current_a == 5.2 and s.setpoint_a == 6 and s.do_charge


def test_parse_connected_but_idle():
    s = parse_properties(payload(work_state=200, power=0, do_charge=False))
    assert s.connected and not s.charging


def test_parse_unplugged():
    s = parse_properties(payload(work_state=100, power=0))
    assert not s.connected


@pytest.mark.parametrize(
    "bad", [{"success": False}, {"success": True, "result": {"properties": []}}]
)
def test_parse_failures(bad):
    with pytest.raises(CannotConnect):
        parse_properties(bad)


def test_unparsable_metrics_do_not_break_the_read():
    data = payload()
    data["result"]["properties"][-1]["value"] = "{non json"
    assert parse_properties(data).power_w == 0


class Recorder(TuyaWallbox):
    def __init__(self, hass, cfg, work_state=200):
        super().__init__(
            hass, region="eu", api_key="k", api_secret="s", device_id="d", wallbox_cfg=lambda: cfg
        )
        self.sent: list = []
        self.work_state = work_state

    async def _request(self, url, post=None):
        if post is None:
            return payload(work_state=self.work_state)
        self.sent.append(post["properties"])
        return {"success": True}


@pytest.fixture
def no_sleep(monkeypatch):
    waited: list[float] = []

    async def fake_sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(tuya_module.asyncio, "sleep", fake_sleep)
    return waited


async def test_start_sequence_with_reboot(hass, no_sleep):
    drv = Recorder(hass, WallboxConfig())
    await drv.async_start(6)
    await hass.async_block_till_done()
    assert drv.sent == [{"x_charge_current": 6}, {"x_do_reboot": True}, {"x_do_charge": True}]
    assert [s for s in no_sleep if s] == [30, 120]


async def test_start_skips_reboot_when_already_working(hass, no_sleep):
    drv = Recorder(hass, WallboxConfig(), work_state=300)
    await drv.async_start(7)
    await hass.async_block_till_done()
    assert drv.sent == [{"x_charge_current": 7}, {"x_do_charge": True}]


async def test_start_without_reboot_option(hass, no_sleep):
    drv = Recorder(hass, WallboxConfig(reboot_before_start=False))
    await drv.async_start(6)
    await hass.async_block_till_done()
    assert {"x_do_reboot": True} not in drv.sent


async def test_current_is_clamped_and_stop_cancels_a_pending_start(hass):
    drv = Recorder(hass, WallboxConfig())
    await drv.async_set_current(40)
    assert drv.sent[-1] == {"x_charge_current": 16}
    await drv.async_start(6)
    await drv.async_stop()
    await hass.async_block_till_done()
    assert drv.sent[-1] == {"x_do_charge": False} and {"x_do_reboot": True} not in drv.sent
