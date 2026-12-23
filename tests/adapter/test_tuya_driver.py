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


REJECTED = {"code": 501, "msg": "request fail with unkown error", "success": False}


class Rejecting(Recorder):
    """Wallbox che rifiuta i primi `rejections` comandi di stop (entrambi i formati)."""

    def __init__(
        self,
        hass,
        cfg,
        rejections,
        *,
        charging_after_reboot=False,
        reboot_ok=True,
    ):
        super().__init__(hass, cfg, work_state=300)
        self.rejections = rejections
        self.charging_after_reboot = charging_after_reboot
        self.reboot_ok = reboot_ok

    async def _request(self, url, post=None):
        if post is None:
            state = 300 if self.charging_after_reboot else 200
            return payload(work_state=state, do_charge=self.charging_after_reboot, power=0)
        props = post["properties"]
        self.sent.append(props)
        is_stop = props in ({"x_do_charge": False}, [{"code": "x_do_charge", "value": False}])
        is_reboot = props in ({"x_do_reboot": True}, [{"code": "x_do_reboot", "value": True}])
        if is_stop and self.rejections > 0:
            if isinstance(props, list):  # il formato alternativo chiude un tentativo
                self.rejections -= 1
            return REJECTED
        if is_reboot and not self.reboot_ok:
            return REJECTED
        return {"success": True}


def stops(drv):
    return [p for p in drv.sent if p == {"x_do_charge": False}]


async def test_stop_rejected_once_is_retried(hass, no_sleep):
    drv = Rejecting(hass, WallboxConfig(), rejections=1)
    note = await drv.async_stop()
    assert note == "Stop riuscito al secondo tentativo"
    assert no_sleep == [10] and len(stops(drv)) == 2
    assert {"x_do_reboot": True} not in drv.sent


async def test_stop_rejected_twice_reboots_and_checks_again(hass, no_sleep):
    drv = Rejecting(hass, WallboxConfig(), rejections=2, charging_after_reboot=True)
    note = await drv.async_stop()
    assert "riavviata" in note
    assert {"x_do_reboot": True} in drv.sent
    await hass.async_block_till_done()
    assert no_sleep[:2] == [10, 120]  # attesa del riavvio, poi verifica
    assert drv.sent[-1] == {"x_do_charge": False}  # caricava ancora: stop ripetuto


async def test_no_second_check_when_reboot_stopped_the_charge(hass, no_sleep):
    drv = Rejecting(hass, WallboxConfig(), rejections=2)
    await drv.async_stop()
    await hass.async_block_till_done()
    assert drv.sent[-1] == {"x_do_reboot": True}


async def test_emergency_reboot_has_a_cooldown(hass, no_sleep):
    drv = Rejecting(hass, WallboxConfig(), rejections=4)
    await drv.async_stop()
    await hass.async_block_till_done()
    with pytest.raises(CannotConnect, match="riavvio di emergenza già fatto"):
        await drv.async_stop()
    assert drv.sent.count({"x_do_reboot": True}) == 1


async def test_stop_failure_is_reported_when_reboot_is_disabled_or_rejected(hass, no_sleep):
    drv = Rejecting(hass, WallboxConfig(reboot_on_stop_failure=False), rejections=2)
    with pytest.raises(CannotConnect, match="501"):
        await drv.async_stop()
    assert {"x_do_reboot": True} not in drv.sent
    drv = Rejecting(hass, WallboxConfig(), rejections=2, reboot_ok=False)
    with pytest.raises(CannotConnect, match="anche il riavvio"):
        await drv.async_stop()


class FakeCloud:
    """Registra le chiamate a tinytuya.Cloud.cloudrequest così come arrivano."""

    def __init__(self, answers):
        self.calls: list = []
        self.answers = list(answers)

    def cloudrequest(self, url, action=None, post=None, query=None):
        self.calls.append({"url": url, "action": action, "post": post})
        return self.answers.pop(0)


def wire_driver(hass, cloud):
    drv = TuyaWallbox(
        hass,
        region="eu",
        api_key="k",
        api_secret="s",
        device_id="dev",
        wallbox_cfg=lambda: WallboxConfig(),
    )
    drv._cloud = cloud
    return drv


ISSUE = "/v2.0/cloud/thing/dev/shadow/properties/issue"


@pytest.mark.parametrize(
    ("command", "properties"),
    [
        (lambda d: d.async_stop(), {"x_do_charge": False}),
        (lambda d: d.async_reboot(), {"x_do_reboot": True}),
        (lambda d: d.async_set_current(10), {"x_charge_current": 10}),
    ],
)
async def test_commands_are_sent_like_the_appdaemon_scripts(hass, command, properties):
    cloud = FakeCloud([{"success": True}])
    await command(wire_driver(hass, cloud))
    assert cloud.calls == [{"url": ISSUE, "action": "POST", "post": {"properties": properties}}]


async def test_alternative_format_matches_the_appdaemon_script(hass):
    cloud = FakeCloud([REJECTED, {"success": True}])
    await wire_driver(hass, cloud).async_reboot()
    assert cloud.calls[1] == {
        "url": ISSUE,
        "action": "POST",
        "post": {"properties": [{"code": "x_do_reboot", "value": True}]},
    }


async def test_offline_wallbox_is_reported_without_retries_or_reboot(hass, no_sleep):
    offline = {"success": True, "result": {"online": False, "update_time": 1797696546}}
    cloud = FakeCloud([REJECTED, REJECTED, offline])
    drv = wire_driver(hass, cloud)
    with pytest.raises(CannotConnect, match="Wallbox offline nel cloud Tuya .*Wi-Fi"):
        await drv.async_stop()
    assert cloud.calls[-1] == {"url": "/v1.0/devices/dev", "action": None, "post": None}
    assert len(cloud.calls) == 3 and no_sleep == []  # niente secondo tentativo né riavvio


async def test_online_wallbox_keeps_the_original_error(hass):
    online = {"success": True, "result": {"online": True}}
    cloud = FakeCloud([REJECTED, REJECTED, online])
    with pytest.raises(CannotConnect, match="Comando rifiutato da Tuya"):
        await wire_driver(hass, cloud).async_reboot()


def test_reported_at_comes_from_the_property_times():
    data = payload()
    for item in data["result"]["properties"]:
        item["time"] = 1797697950000 if item["code"] == "x_work_state" else 1772268949000
    assert parse_properties(data).reported_at.timestamp() == 1797697950


class FakeDevice:
    """Sostituto di tinytuya.Device: registra i DP scritti, risponde con `answer`."""

    sent: list = []
    answer: dict | None = None

    def __init__(self, dev_id, address=None, local_key=None, version=None, persist=False):
        assert (address, version) == ("192.168.88.98", 3.5)

    def set_socketTimeout(self, s):
        pass

    def set_socketRetryLimit(self, n):
        pass

    def status(self):
        return FakeDevice.answer

    def set_value(self, dp, value):
        FakeDevice.sent.append((dp, value))
        return FakeDevice.answer

    def close(self):
        pass


@pytest.fixture
def fake_lan():
    import sys
    import types

    module = types.SimpleNamespace(Device=FakeDevice)
    saved = sys.modules.get("tinytuya")
    sys.modules["tinytuya"] = module
    FakeDevice.sent = []
    yield FakeDevice
    if saved is not None:
        sys.modules["tinytuya"] = saved
    else:
        del sys.modules["tinytuya"]


def lan_driver(hass, cloud):
    drv = TuyaWallbox(
        hass,
        region="eu",
        api_key="k",
        api_secret="s",
        device_id="dev",
        wallbox_cfg=lambda: WallboxConfig(),
        local_host="192.168.88.98",
        local_key="0123456789abcdef",
        local_version=3.5,
    )
    drv._cloud = cloud
    return drv


async def test_lan_read_uses_the_dp_numbers(hass, fake_lan):
    fake_lan.answer = {
        "dps": {"101": 300, "102": '{"L1":[2210,93,0],"p":20}', "109": "WORKING", "150": 10}
    }
    cloud = FakeCloud([])
    state = await lan_driver(hass, cloud).async_read()
    assert state.charging and state.setpoint_a == 10 and state.voltage_v == 221.0
    assert state.reported_at is not None and cloud.calls == []


async def test_lan_stop_writes_dp_140_without_the_cloud(hass, fake_lan):
    fake_lan.answer = {"dps": {"109": "IDLE"}}
    cloud = FakeCloud([])
    assert await lan_driver(hass, cloud).async_stop() is None
    assert fake_lan.sent == [(140, False)] and cloud.calls == []


async def test_lan_failure_falls_back_to_the_cloud(hass, fake_lan):
    fake_lan.answer = {"Error": "Network Error: Device Unreachable", "Err": "905"}
    cloud = FakeCloud([{"success": True}])
    await lan_driver(hass, cloud).async_set_current(8)
    assert fake_lan.sent == [(150, 8)]
    assert cloud.calls[0]["post"] == {"properties": {"x_charge_current": 8}}


async def test_factory_reset_can_never_be_written_on_the_lan(hass, fake_lan):
    drv = lan_driver(hass, FakeCloud([]))
    with pytest.raises(CannotConnect, match="non scrivibili"):
        await drv._issue({"x_do_reset": True})
    assert fake_lan.sent == []


async def test_lan_pauses_after_a_failure(hass, fake_lan):
    fake_lan.answer = {"Error": "Network Error: Device Unreachable", "Err": "905"}
    cloud = FakeCloud([{"success": True}, {"success": True}])
    drv = lan_driver(hass, cloud)
    await drv.async_set_current(8)
    await drv.async_set_current(9)
    assert fake_lan.sent == [(150, 8)]  # il secondo comando va subito al cloud
    assert len(cloud.calls) == 2
