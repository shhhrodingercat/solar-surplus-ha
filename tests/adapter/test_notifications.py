"""Test dello script di notifica d'esempio (examples/notifications/script_notifica.yaml)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from homeassistant.components.script import DOMAIN as SCRIPT_DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

EX = Path(__file__).parents[2] / "examples" / "notifications"


def _load(name: str) -> dict:
    return yaml.safe_load((EX / name).read_text(encoding="utf-8"))


_CFG = {SCRIPT_DOMAIN: _load("script_notifica.yaml")}


@pytest.fixture
async def setup(hass: HomeAssistant):
    calls: dict[str, list[ServiceCall]] = {"admin": [], "user": [], "persistent": []}

    async def _mk(name):
        async def handler(call: ServiceCall):
            calls[name].append(call)

        hass.services.async_register("notify", name, handler)

    async def persistent(call: ServiceCall):
        calls["persistent"].append(call)

    hass.services.async_register("persistent_notification", "create", persistent)
    await _mk("admin")
    await _mk("user")
    assert await async_setup_component(hass, SCRIPT_DOMAIN, _CFG)
    await hass.async_block_till_done()
    return calls


async def _run(hass, **fields):
    await hass.services.async_call(SCRIPT_DOMAIN, "notifica", fields, blocking=True)


async def test_admin_only(hass, setup):
    await _run(hass, target="admin", message="ciao", title="T")
    assert len(setup["admin"]) == 1 and not setup["user"]
    c = setup["admin"][0].data
    assert c["message"] == "ciao" and c["title"] == "T"


async def test_both(hass, setup):
    await _run(hass, target="both", message="ciao")
    assert len(setup["admin"]) == 1 and len(setup["user"]) == 1


async def test_fields_mapped(hass, setup):
    await _run(hass, target="user", message="m", tag="x", channel="c", importance="high",
               ttl=0, sticky=True, ongoing=True, progress=40, progress_max=200,
               color="#00ff00", icon="mdi:car", url="/lovelace/0",
               actions=[{"action": "A", "title": "Ok"}])
    d = setup["user"][0].data["data"]
    assert d["tag"] == "x" and d["channel"] == "c" and d["importance"] == "high"
    assert d["ttl"] == 0 and d["sticky"] == "true" and d["ongoing"] is True
    assert d["progress"] == 40 and d["progress_max"] == 200
    assert d["color"] == "#00ff00" and d["notification_icon"] == "mdi:car"
    assert d["clickAction"] == "/lovelace/0"
    assert d["actions"] == [{"action": "A", "title": "Ok"}]


async def test_extra_data_merged(hass, setup):
    await _run(hass, target="admin", message="m", tag="x", data={"subject": "s"})
    d = setup["admin"][0].data["data"]
    assert d["tag"] == "x" and d["subject"] == "s"


async def test_clear(hass, setup):
    await _run(hass, target="both", clear=True, tag="ev")
    for g in ("admin", "user"):
        assert setup[g][0].data["message"] == "clear_notification"
        assert setup[g][0].data["data"] == {"tag": "ev"}


async def test_ha_notification_copy(hass, setup):
    await _run(hass, target="admin", message="m", ha_notification=True)
    assert len(setup["persistent"]) == 1


@pytest.mark.parametrize(
    "fields",
    [
        {"target": "admin", "clear": True},
        {"target": "boh", "message": "m"},
        {"target": "admin", "message": ""},
    ],
)
async def test_errors_are_reported_and_nothing_is_sent(hass, setup, fields):
    try:
        await _run(hass, **fields)
    except HomeAssistantError:
        pass  # a seconda della versione di HA l'errore arriva o no al chiamante
    assert not setup["admin"] and not setup["user"]
    assert len(setup["persistent"]) == 1


async def test_missing_group_does_not_block_the_other(hass):
    got = []

    async def handler(call):
        got.append(call)

    hass.services.async_register("notify", "user", handler)
    assert await async_setup_component(hass, SCRIPT_DOMAIN, _CFG)
    await hass.async_block_till_done()
    try:
        await _run(hass, target="both", message="m")
    except HomeAssistantError:
        pass
    assert len(got) == 1


def test_groups_example_is_valid():
    cfg = _load("notify_groups.yaml")
    assert {n["name"] for n in cfg["notify"]} == {"admin", "user"}
