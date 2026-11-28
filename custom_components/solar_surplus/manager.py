"""Orchestrazione: collega il core puro a Home Assistant.

Il manager legge le sorgenti, interroga la wallbox, esegue il controllore, applica i
comandi (o, in dry-run, li registra soltanto), salva lo stato e notifica le entità.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_time,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_DECISION, LOG_SIZE, SAVE_DELAY_S, STORAGE_VERSION
from .core import (
    Command,
    CommandKind,
    Config,
    Controller,
    Decision,
    Estimate,
    Inputs,
    LogEntry,
    Mode,
    NightPlan,
    estimate,
    load_config,
    plan_night_start,
)
from .drivers import CannotConnect, WallboxDriver, WallboxState
from .settings import DEFAULT_MANUAL_CURRENT_A, INT_KEYS, NUMBER_BY_KEY
from .yaml_config import LoadedConfig, PowerSource

_LOGGER = logging.getLogger(__name__)


def _set_path(data: dict[str, Any], dotted: str, value: Any) -> None:
    node = data
    *parents, leaf = dotted.split(".")
    for key in parents:
        node = node.setdefault(key, {})
    node[leaf] = value


def _get_path(obj: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        obj = getattr(obj, part)
    return obj


def _parse_hhmm(value: str) -> tuple[int, int]:
    hours, minutes = value.split(":")[:2]
    return int(hours), int(minutes)


class SolarSurplusManager:
    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        loaded: LoadedConfig,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.loaded = loaded
        self.driver: WallboxDriver | None = None

        self.cfg: Config = loaded.core
        self.controller = Controller(self.cfg)
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )

        # impostazioni persistenti
        self.overrides: dict[str, Any] = {}
        self.manual_current_a: int = DEFAULT_MANUAL_CURRENT_A
        self.dry_run: bool = True
        self.enabled: bool = True
        self.skip_night: bool = False
        self.telework_tomorrow: bool = False
        self.night_plan_start: datetime | None = None

        # stato di esecuzione
        self.wallbox: WallboxState | None = None
        self.wallbox_ok: bool = False
        self.wallbox_time: datetime | None = None
        self.estimate: Estimate | None = None
        self.problem: str | None = None
        self.log: deque[dict[str, Any]] = deque(maxlen=LOG_SIZE)
        self.session_solar_kwh = 0.0
        self.session_grid_kwh = 0.0
        self.session_start: datetime | None = None

        self._virtual_setpoint: int | None = None
        self._pending_start_deadline: datetime | None = None
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []
        self._poll_unsub: Callable[[], None] | None = None
        self._night_unsub: Callable[[], None] | None = None
        self._eval_lock = asyncio.Lock()
        self._poll_lock = asyncio.Lock()
        self._last_poll: datetime | None = None
        self._was_charging = False
        self._reported_problem: str | None = None
        self._quick_poll = False

    # ------------------------------------------------------------------ ciclo di vita

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.entry.entry_id)},
            name="Solar Surplus",
            manufacturer="Solar Surplus",
            model="Wallbox Tuya (cloud)",
        )

    async def async_setup(self) -> None:
        await self._load_store()
        assert self.driver is not None
        self.wallbox = await self.driver.async_read()  # CannotConnect/InvalidAuth: gestiti a monte
        self.wallbox_ok = True
        self.wallbox_time = dt_util.utcnow()
        self._virtual_setpoint = self.wallbox.setpoint_a
        self._was_charging = self.wallbox.charging

        opts = self.loaded.driver
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self.async_evaluate, timedelta(seconds=opts.evaluate_s)
            )
        )
        hh, mm = _parse_hhmm(self.cfg.night.telework_check_time)
        self._unsubs.append(
            async_track_time_change(self.hass, self._telework_check, hour=hh, minute=mm, second=0)
        )
        hh, mm = _parse_hhmm(self.cfg.night.plan_time)
        self._unsubs.append(
            async_track_time_change(self.hass, self._night_plan, hour=hh, minute=mm, second=0)
        )
        self._restore_night_schedule()
        self._schedule_poll()
        self._record_system(
            "started", "Integrazione avviata" + (" in dry-run" if self.dry_run else "")
        )

    async def async_shutdown(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._poll_unsub:
            self._poll_unsub()
            self._poll_unsub = None
        if self._night_unsub:
            self._night_unsub()
            self._night_unsub = None
        if self.driver:
            await self.driver.async_shutdown()
        await self._store.async_save(self._store_data())

    # ------------------------------------------------------------------ listener

    def add_listener(self, callback: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(callback)

        def remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return remove

    def _notify(self) -> None:
        for callback in list(self._listeners):
            callback()

    # ------------------------------------------------------------------ persistenza

    def _store_data(self) -> dict[str, Any]:
        c = self.controller
        return {
            "overrides": self.overrides,
            "manual_current_a": self.manual_current_a,
            "dry_run": self.dry_run,
            "enabled": self.enabled,
            "skip_night": self.skip_night,
            "telework_tomorrow": self.telework_tomorrow,
            "mode": c.mode.value,
            "stop_deadline": c.stop_deadline.isoformat() if c.stop_deadline else None,
            "last_stop": c.last_stop.isoformat() if c.last_stop else None,
            "night_start": self.night_plan_start.isoformat() if self.night_plan_start else None,
        }

    def _persist(self) -> None:
        self._store.async_delay_save(self._store_data, SAVE_DELAY_S)

    async def _load_store(self) -> None:
        data = await self._store.async_load() or {}
        for key, value in (data.get("overrides") or {}).items():
            if key in NUMBER_BY_KEY or key in {"night.ready_time", "wallbox.reboot_before_start"}:
                self.overrides[key] = value
        try:
            self._rebuild_cfg()
        except ValueError:
            _LOGGER.warning("Impostazioni salvate non valide: uso il YAML")
            self.overrides.clear()
            self._rebuild_cfg()
        self.manual_current_a = int(data.get("manual_current_a", DEFAULT_MANUAL_CURRENT_A))
        self.dry_run = bool(data.get("dry_run", True))
        self.enabled = bool(data.get("enabled", True))
        self.skip_night = bool(data.get("skip_night", False))
        self.telework_tomorrow = bool(data.get("telework_tomorrow", False))

        def parse(value: str | None) -> datetime | None:
            return dt_util.parse_datetime(value) if value else None

        try:
            mode = Mode(data.get("mode", Mode.IDLE.value))
        except ValueError:
            mode = Mode.IDLE
        self.controller.restore(
            mode, parse(data.get("stop_deadline")), parse(data.get("last_stop"))
        )
        self.night_plan_start = parse(data.get("night_start"))

    # ------------------------------------------------------------------ impostazioni

    def _rebuild_cfg(self) -> None:
        raw = copy.deepcopy(self.loaded.core_raw)
        for key, value in self.overrides.items():
            if key == "manual_current_a":
                continue
            _set_path(raw, key, int(value) if key in INT_KEYS else value)
        cfg = load_config(raw)
        self.cfg = cfg
        self.controller.cfg = cfg

    def get_number(self, key: str) -> float:
        if key == "manual_current_a":
            return self.manual_current_a
        return _get_path(self.cfg, key)

    async def async_set_number(self, key: str, value: float) -> None:
        if key == "manual_current_a":
            self.manual_current_a = int(value)
            if self.controller.mode is Mode.MANUAL and not self.dry_run and self.driver:
                await self.driver.async_set_current(self.manual_current_a)
            self._persist()
            self._notify()
            return
        previous = self.overrides.get(key)
        self.overrides[key] = int(value) if key in INT_KEYS else value
        try:
            self._rebuild_cfg()
        except ValueError as err:
            if previous is None:
                self.overrides.pop(key, None)
            else:
                self.overrides[key] = previous
            self._rebuild_cfg()
            raise ServiceValidationError(str(err)) from err
        self._record_system("setting", f"Impostazione {key} = {value}")
        self._persist()
        self._notify()

    async def async_set_ready_time(self, value: str) -> None:
        self.overrides["night.ready_time"] = value
        self._rebuild_cfg()
        self._persist()
        self._notify()

    async def async_set_reboot(self, value: bool) -> None:
        self.overrides["wallbox.reboot_before_start"] = value
        self._rebuild_cfg()
        self._persist()
        self._notify()

    async def async_reset_settings(self) -> None:
        self.overrides.clear()
        self.manual_current_a = DEFAULT_MANUAL_CURRENT_A
        self._rebuild_cfg()
        self._record_system("reset", "Impostazioni ripristinate dal file YAML")
        self._persist()
        self._notify()

    # ------------------------------------------------------------------ interruttori e modi

    async def async_set_dry_run(self, value: bool) -> None:
        if value == self.dry_run:
            return
        self.dry_run = value
        if value:
            self._virtual_setpoint = self.wallbox.setpoint_a if self.wallbox else None
            self._record_system("dry_run_on", "Dry-run attivato: i comandi non vengono più inviati")
        else:
            # si adotta la realtà: nessuna sessione virtuale passa nel mondo reale
            charging = bool(self.wallbox and self.wallbox.charging)
            if charging and self.controller.mode is Mode.IDLE:
                self.controller.restore(Mode.SOLAR, None, None)
                self._record_system(
                    "adopted", "Passaggio ad Attivo: sessione in corso adottata come solare"
                )
            elif not charging and self.controller.mode is not Mode.IDLE:
                self.controller.restore(Mode.IDLE, None, None)
            self._pending_start_deadline = None
            self._record_system("dry_run_off", "Dry-run disattivato: i comandi vengono inviati")
        self._persist()
        self._notify()
        await self.async_evaluate()

    async def async_set_enabled(self, value: bool) -> None:
        self.enabled = value
        self._persist()
        self._notify()
        await self.async_evaluate()

    async def async_set_skip_night(self, value: bool) -> None:
        self.skip_night = value
        self._persist()
        self._notify()

    @property
    def control_mode(self) -> str:
        return "Manuale" if self.controller.mode is Mode.MANUAL else "Automatico"

    async def async_set_control_mode(self, value: str) -> None:
        async with self._eval_lock:
            inp = self._build_inputs(strict=False)
            if inp is None:
                raise ServiceValidationError("Wallbox non raggiungibile")
            if value == "Manuale" and self.controller.mode is not Mode.MANUAL:
                decision = self.controller.enter_manual(inp, self.manual_current_a)
            elif value == "Automatico" and self.controller.mode is Mode.MANUAL:
                decision = self.controller.exit_manual(inp)
            else:
                return
            await self._handle(decision, inp)
            self._persist()
            self._notify()

    async def async_reboot_wallbox(self) -> None:
        if self.dry_run:
            self._record_system("reboot_skipped", "[DRY-RUN] avrei riavviato la wallbox")
            return
        assert self.driver is not None
        await self.driver.async_reboot()
        self._record_system("reboot", "Riavvio della wallbox richiesto")

    # ------------------------------------------------------------------ lettura sorgenti

    def _power_w(self, source: PowerSource) -> float | None:
        state = self.hass.states.get(source.entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        if source.scale is not None:
            return value * source.scale
        unit = state.attributes.get("unit_of_measurement")
        if unit == "kW":
            return value * 1000
        if unit == "MW":
            return value * 1_000_000
        return value

    def _float_state(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    def _build_inputs(self, *, strict: bool = True) -> Inputs | None:
        src = self.loaded.sources
        production = self._power_w(src.production)
        meter = self._power_w(src.meter)
        missing = [
            name
            for name, value in (("produzione", production), ("contatore", meter))
            if value is None
        ]
        sun = self.hass.states.get(src.sun)
        if sun is None or sun.state in ("unknown", "unavailable"):
            missing.append("sole")
        if self.wallbox is None or not self.wallbox_ok:
            missing.append("wallbox")
        self._set_problem(", ".join(missing) if missing else None)
        if strict and missing:
            return None
        wb = self.wallbox
        if wb is None:
            return None
        setpoint = wb.setpoint_a
        if self.dry_run and self._virtual_setpoint is not None:
            setpoint = self._virtual_setpoint
        return Inputs(
            now=dt_util.utcnow(),
            production_w=production or 0.0,
            net_meter_w=meter or 0.0,
            wallbox_w=wb.power_w,
            wallbox_connected=wb.connected,
            wallbox_charging=wb.charging,
            current_setpoint_a=setpoint,
            sun_up=bool(sun and sun.state == "above_horizon"),
            enabled=self.enabled,
            car_battery_pct=self._float_state(src.car_battery),
            remaining_production_kwh=self._float_state(src.remaining_production),
            shadow=self.dry_run,
        )

    def _set_problem(self, problem: str | None) -> None:
        self.problem = problem
        if problem != self._reported_problem:
            if problem:
                self._record_system(
                    "source_unavailable", f"Sorgenti non disponibili: {problem}", "warning"
                )
            elif self._reported_problem:
                self._record_system("source_restored", "Sorgenti di nuovo disponibili")
            self._reported_problem = problem

    # ------------------------------------------------------------------ polling della wallbox

    def _poll_interval(self) -> float:
        busy = self.controller.mode is not Mode.IDLE or self._pending_start_deadline is not None
        opts = self.loaded.driver
        return opts.poll_active_s if busy else opts.poll_idle_s

    def _schedule_poll(self, delay: float | None = None) -> None:
        if self._poll_unsub:
            self._poll_unsub()
        self._poll_unsub = async_call_later(
            self.hass, delay if delay is not None else self._poll_interval(), self._poll
        )

    async def _poll(self, _now: datetime | None = None) -> None:
        async with self._poll_lock:
            assert self.driver is not None
            try:
                state = await self.driver.async_read()
            except CannotConnect as err:
                if self.wallbox_ok:
                    self._record_system(
                        "cloud_unreachable", f"Wallbox non raggiungibile: {err}", "warning"
                    )
                self.wallbox_ok = False
                self._notify()
                self._schedule_poll()
                return
            if not self.wallbox_ok:
                self._record_system("cloud_restored", "Wallbox di nuovo raggiungibile")
            self.wallbox, self.wallbox_ok = state, True
            now = dt_util.utcnow()
            self._update_session(state, now)
            self.wallbox_time = now
        await self.async_evaluate()
        delay = 20 if self._quick_poll else None
        self._quick_poll = False
        self._schedule_poll(delay)

    def _update_session(self, state: WallboxState, now: datetime) -> None:
        if state.charging and not self._was_charging:
            self.session_solar_kwh = self.session_grid_kwh = 0.0
            self.session_start = now
        if state.charging and self._last_poll is not None and self.estimate is not None:
            hours = min((now - self._last_poll).total_seconds(), 600) / 3600
            solar = min(state.power_w, self.estimate.gross_surplus_w)
            self.session_solar_kwh += solar * hours / 1000
            self.session_grid_kwh += (state.power_w - solar) * hours / 1000
        self._was_charging = state.charging
        self._last_poll = now

    # ------------------------------------------------------------------ valutazione

    async def async_evaluate(self, _now: datetime | None = None) -> None:
        async with self._eval_lock:
            inp = self._build_inputs()
            if inp is None:
                self._notify()
                return
            self.estimate = estimate(
                inp.production_w, inp.net_meter_w, inp.wallbox_w, self.cfg.estimator
            )
            await self._check_pending_start(inp)
            decision = self.controller.evaluate(inp)
            await self._handle(decision, inp)
            self._persist()
            self._notify()

    async def _check_pending_start(self, inp: Inputs) -> None:
        deadline = self._pending_start_deadline
        if deadline is None:
            return
        if inp.wallbox_charging:
            self._pending_start_deadline = None
        elif inp.now >= deadline:
            self._pending_start_deadline = None
            if self.controller.mode in (Mode.SOLAR, Mode.NIGHT):
                decision = self.controller.reset(
                    inp, "start_failed", "Avvio non riuscito: la wallbox non sta caricando"
                )
                await self._handle(decision, inp)

    async def _handle(self, decision: Decision, inp: Inputs) -> None:
        for entry in decision.logs:
            self._record(entry)
        for command in decision.commands:
            await self._execute(command, inp)

    async def _execute(self, command: Command, inp: Inputs) -> None:
        if self.dry_run:
            if command.kind in (CommandKind.START, CommandKind.SET_CURRENT):
                self._virtual_setpoint = command.current_a
            return
        assert self.driver is not None
        try:
            if command.kind is CommandKind.START:
                await self.driver.async_start(command.current_a or self.cfg.solar.base_current_a)
                self._pending_start_deadline = inp.now + timedelta(
                    seconds=self.driver.start_latency_s + self.loaded.driver.start_confirm_s
                )
            elif command.kind is CommandKind.STOP:
                await self.driver.async_stop()
                self._pending_start_deadline = None
            elif command.kind is CommandKind.SET_CURRENT and command.current_a:
                await self.driver.async_set_current(command.current_a)
        except CannotConnect as err:
            self._record_system(
                "command_failed", f"Comando {command.kind.value} non riuscito: {err}", "warning"
            )
            return
        self._quick_poll = True
        self._schedule_poll(20)

    # ------------------------------------------------------------------ ricarica notturna

    async def _telework_check(self, now: datetime) -> None:
        tomorrow = dt_util.now() + timedelta(days=1)
        weekend = tomorrow.weekday() >= 5
        events = False
        calendar = self.loaded.sources.telework_calendar
        if calendar:
            day = tomorrow.strftime("%Y-%m-%d")
            try:
                response = await self.hass.services.async_call(
                    "calendar",
                    "get_events",
                    {
                        "entity_id": calendar,
                        "start_date_time": f"{day}T00:00:00",
                        "end_date_time": f"{day}T23:59:59",
                    },
                    blocking=True,
                    return_response=True,
                )
                events = len(response.get(calendar, {}).get("events", [])) > 0
            except Exception as err:  # il calendario non deve fermare la pianificazione
                self._record_system(
                    "calendar_failed", f"Calendario non leggibile: {err}", "warning"
                )
        self.telework_tomorrow = weekend or events
        reason = "weekend" if weekend else ("telelavoro" if events else "giorno in ufficio")
        self._record_system("telework", f"Domani: {reason}")
        self._persist()
        self._notify()

    async def _night_plan(self, now: datetime) -> None:
        if self.skip_night:
            self.skip_night = False
            self._clear_night_schedule()
            self._record_system("night_skipped", "Ricarica notturna saltata su richiesta")
            self._persist()
            self._notify()
            return
        battery = self._float_state(self.loaded.sources.car_battery)
        if battery is None:
            self._record_system(
                "night_plan_failed", "Batteria dell'auto non disponibile", "warning"
            )
            return
        plan = plan_night_start(
            dt_util.now(), battery, self.cfg.night, telework_tomorrow=self.telework_tomorrow
        )
        if plan is None:
            self._clear_night_schedule()
            self._record_system("night_not_needed", "Nessuna ricarica notturna necessaria")
        else:
            self._schedule_night(plan)
        self._persist()
        self._notify()

    def _clear_night_schedule(self) -> None:
        if self._night_unsub:
            self._night_unsub()
            self._night_unsub = None
        self.night_plan_start = None

    def _schedule_night(self, plan: NightPlan) -> None:
        self._clear_night_schedule()
        self.night_plan_start = plan.start
        self._record_system(
            "night_planned",
            f"Ricarica notturna pianificata alle {dt_util.as_local(plan.start):%H:%M} "
            f"({plan.energy_kwh:.1f} kWh, {plan.duration_h:.1f} h)",
        )
        self._night_unsub = async_track_point_in_time(self.hass, self._night_start, plan.start)

    def _restore_night_schedule(self) -> None:
        start = self.night_plan_start
        if start and start > dt_util.utcnow():
            self._night_unsub = async_track_point_in_time(self.hass, self._night_start, start)
        else:
            self.night_plan_start = None

    async def _night_start(self, _now: datetime) -> None:
        self._clear_night_schedule()
        async with self._eval_lock:
            inp = self._build_inputs()
            if inp is None:
                self._record_system(
                    "night_skipped", "Notte saltata: dati non disponibili", "warning"
                )
                return
            decision = self.controller.start_night(inp)
            await self._handle(decision, inp)
            self._persist()
            self._notify()

    # ------------------------------------------------------------------ log

    def _mode_entity_id(self) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.entry.entry_id}_mode"
        )

    def _record(self, entry: LogEntry) -> None:
        prefix = "[DRY-RUN] " if self.dry_run else "[ESEGUITO] "
        self._store_log(entry.time, entry.level, entry.code, prefix + entry.message)

    def _record_system(self, code: str, message: str, level: str = "info") -> None:
        self._store_log(dt_util.utcnow(), level, code, message)

    def _store_log(self, time: datetime, level: str, code: str, message: str) -> None:
        self.log.appendleft(
            {"time": time.isoformat(), "level": level, "code": code, "message": message}
        )
        _LOGGER.log(logging.WARNING if level == "warning" else logging.INFO, message)
        self.hass.bus.async_fire(
            EVENT_DECISION,
            {
                "code": code,
                "message": message,
                "level": level,
                "dry_run": self.dry_run,
                "mode": self.controller.mode.value,
            },
        )
        if self.hass.services.has_service("logbook", "log"):
            data: dict[str, Any] = {"name": "Solar Surplus", "message": message}
            entity_id = self._mode_entity_id()
            if entity_id:
                data["entity_id"] = entity_id
            self.hass.async_create_task(
                self.hass.services.async_call("logbook", "log", data), eager_start=True
            )
