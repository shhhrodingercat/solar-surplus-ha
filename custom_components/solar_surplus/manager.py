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
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_INITIAL_SETTINGS,
    DOMAIN,
    EVENT_DECISION,
    LOG_SIZE,
    SAVE_DELAY_S,
    STORAGE_VERSION,
)
from .core import (
    DAYS,
    Command,
    CommandKind,
    Config,
    Controller,
    Decision,
    Estimate,
    Inputs,
    LogEntry,
    Mode,
    NightConfig,
    NightPlan,
    day_need,
    estimate,
    load_config,
    next_morning,
    next_ready,
    plan_night,
    ready_time_for,
)
from .drivers import CannotConnect, WallboxDriver, WallboxState
from .readings import read_power_w
from .settings import CONTROL_MODES, DEFAULT_MANUAL_CURRENT_A, INT_KEYS, NUMBER_BY_KEY
from .yaml_config import REQUIRED_SOURCES, LoadedConfig, PowerSource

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


# stop che il controllore ripete da solo finché vede la wallbox in carica
REPEATED_STOPS = {"unauthorized", "disabled"}
# oltre questo tempo uno stop si ripete anche senza dati nuovi (la wallbox potrebbe caricare)
STOP_HOLD_MAX = timedelta(minutes=15)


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
        self.vacation: bool = False
        self.vacation_return: date | None = None
        self.need_choice: tuple[date, bool] | None = None
        """Scelta esplicita «serve / non serve» per un mattino preciso."""
        self.night_decided_until: datetime | None = None
        """Mattino a cui si riferisce l'ultima pianificazione notturna (per ricalcolarla)."""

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
        self._last_stop_sent: datetime | None = None
        self._stop_held = False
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
        self.start_status: tuple[str, str] | None = None
        self._start_category: str | None = None
        self._now: Callable[[], datetime] = dt_util.now
        """Ora locale corrente: iniettabile nei test per la pianificazione notturna."""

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
        self._unsubs.append(
            async_track_time_change(self.hass, self._daily_housekeeping, hour=0, minute=0, second=5)
        )
        if self.loaded.sources.car_battery:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [self.loaded.sources.car_battery], self._battery_changed
                )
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
            "vacation": self.vacation,
            "vacation_return": self.vacation_return.isoformat() if self.vacation_return else None,
            "need_choice": (
                [self.need_choice[0].isoformat(), self.need_choice[1]] if self.need_choice else None
            ),
            "night_decided_until": (
                self.night_decided_until.isoformat() if self.night_decided_until else None
            ),
        }

    def _persist(self) -> None:
        self._store.async_delay_save(self._store_data, SAVE_DELAY_S)

    async def _load_store(self) -> None:
        data = await self._store.async_load() or {}
        if not data:  # primo avvio: soglie scelte nel config flow
            data = {"overrides": dict(self.entry.data.get(CONF_INITIAL_SETTINGS) or {})}
        for key, value in (data.get("overrides") or {}).items():
            if (
                key in NUMBER_BY_KEY
                or key in {"night.ready_time", "wallbox.reboot_before_start"}
                or self._is_day_key(key)
            ):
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
        self.vacation = bool(data.get("vacation", False))
        self.vacation_return = (
            dt_util.parse_date(data["vacation_return"]) if data.get("vacation_return") else None
        )
        choice = data.get("need_choice")
        parsed = dt_util.parse_date(choice[0]) if choice else None
        self.need_choice = (parsed, bool(choice[1])) if choice and parsed else None
        self.night_decided_until = parse(data.get("night_decided_until"))

    # ------------------------------------------------------------------ impostazioni

    def _rebuild_cfg(self) -> None:
        raw = copy.deepcopy(self.loaded.core_raw)
        for key, value in self.overrides.items():
            if key == "manual_current_a" or self._is_day_key(key):
                continue
            _set_path(raw, key, int(value) if key in INT_KEYS else value)
        self._apply_schedule_overrides(raw)
        cfg = load_config(raw)
        self.cfg = cfg
        self.controller.cfg = cfg

    @staticmethod
    def _is_day_key(key: str) -> bool:
        parts = key.split(".")
        return (
            len(parts) == 4
            and parts[:2] == ["night", "day"]
            and parts[2] in DAYS
            and parts[3] in {"enabled", "ready_time"}
        )

    def _apply_schedule_overrides(self, raw: dict[str, Any]) -> None:
        """Applica le scelte per singolo giorno sopra giorni e ore del YAML (o predefiniti)."""
        night = raw.setdefault("night", {})
        days = list(night.get("days", NightConfig().days))
        times = dict(night.get("day_ready_time", {}))
        for key, value in self.overrides.items():
            if not self._is_day_key(key):
                continue
            _, _, day, field = key.split(".")
            if field == "enabled":
                if value and day not in days:
                    days.append(day)
                elif not value and day in days:
                    days.remove(day)
            else:
                times[day] = value
        night["days"] = [day for day in DAYS if day in days]
        night["day_ready_time"] = times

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
        if key.startswith("night."):
            await self._maybe_replan()

    async def async_set_ready_time(self, value: str) -> None:
        self.overrides["night.ready_time"] = value
        self._rebuild_cfg()
        await self._settings_changed()

    def day_enabled(self, day: str) -> bool:
        return day in self.cfg.night.days

    def day_ready_time(self, day: str) -> str:
        return ready_time_for(self.cfg.night, day)

    @property
    def next_ready_time(self) -> datetime | None:
        return next_ready(self._now(), self.cfg.night, **self._day_choices())

    # ------------------------------------------------------------------ serve l'auto, ferie

    def _vacation_until(self) -> date | None:
        if not self.vacation:
            return None
        return self.vacation_return or date.max

    def _day_choices(self) -> dict[str, Any]:
        return {
            "telework_tomorrow": self.telework_tomorrow,
            "vacation_until": self._vacation_until(),
            "choice": self.need_choice,
        }

    @property
    def need_day(self) -> date:
        """Il giorno di cui parla «Domani serve l'auto»: il prossimo mattino."""
        return next_morning(self._now(), self.cfg.night).date()

    def _need(self) -> tuple[bool, str]:
        now = self._now()
        return day_need(
            self.need_day,
            self.cfg.night,
            tomorrow=now.date() + timedelta(days=1),
            **self._day_choices(),
        )

    @property
    def need_tomorrow(self) -> bool:
        return self._need()[0]

    @property
    def need_attributes(self) -> dict[str, Any]:
        need, reason = self._need()
        labels = {
            "choice": "scelta a mano",
            "vacation": "ferie",
            "telework": "telelavoro",
            "not_scheduled": "giorno non in programma",
            "scheduled": "giorno in programma",
        }
        return {"giorno": self.need_day.isoformat(), "motivo": labels[reason]}

    @property
    def choice_matters(self) -> bool | None:
        """La batteria è tra la soglia di sicurezza e la carica minima: la risposta decide."""
        battery = self._float_state(self.loaded.sources.car_battery)
        if battery is None:
            return None
        night = self.cfg.night
        return night.safety_battery_pct <= battery < night.min_battery_pct

    async def async_set_need_tomorrow(self, value: bool) -> None:
        day = self.need_day
        self.need_choice = (day, bool(value))
        self._record_system(
            "need_choice",
            f"Auto pronta il {day:%d/%m}: {'serve' if value else 'non serve'} (scelta a mano)",
        )
        await self._settings_changed()

    async def async_set_vacation(self, value: bool) -> None:
        self.vacation = bool(value)
        if value:
            until = f" fino al {self.vacation_return:%d/%m}" if self.vacation_return else ""
            self._record_system("vacation", f"In ferie{until}: niente ricarica notturna")
        else:
            self._record_system("vacation", "Ferie finite")
        await self._settings_changed()

    async def async_set_vacation_return(self, value: date | None) -> None:
        self.vacation_return = value
        await self._settings_changed()

    async def _settings_changed(self) -> None:
        self._persist()
        self._notify()
        await self._maybe_replan()

    async def _maybe_replan(self) -> None:
        """Dopo la pianificazione serale, un cambio che la riguarda la rifà subito.

        Vale fino al mattino a cui si riferisce, ma non se la ricarica notturna è già partita.
        """
        decided = self.night_decided_until
        if decided is None or self._now() >= decided:
            return
        if self.controller.mode is Mode.NIGHT:
            return
        await self._night_plan(self._now(), replan=True)

    async def _battery_changed(self, _event: Any) -> None:
        """Batteria aggiornata dopo la pianificazione serale, senza una notte in programma.

        Succede quando l'auto rientra dopo le 21:00: alle 21:00 la batteria era quella della
        partenza (sufficiente o illeggibile) e la notte non era stata pianificata.
        """
        if self.night_plan_start is not None:
            return
        if self.wallbox is not None and not self.wallbox.connected:
            return
        await self._maybe_replan()

    async def _daily_housekeeping(self, _now: datetime) -> None:
        """Dopo mezzanotte: toglie le scelte scadute e chiude le ferie al rientro."""
        today = self._now().date()
        changed = False
        if self.need_choice and self.need_choice[0] < today:
            self.need_choice = None
            changed = True
        if self.vacation and self.vacation_return and self.vacation_return <= today:
            self.vacation = False
            self._record_system("vacation", "Rientro dalle ferie: programmazione normale")
            changed = True
        if changed:
            self._persist()
        self._notify()  # «Domani serve l'auto» ora parla di un altro giorno

    async def async_set_day_enabled(self, day: str, value: bool) -> None:
        self.overrides[f"night.day.{day}.enabled"] = bool(value)
        self._rebuild_cfg()
        await self._settings_changed()

    async def async_set_day_time(self, day: str, value: str) -> None:
        self.overrides[f"night.day.{day}.ready_time"] = value
        self._rebuild_cfg()
        await self._settings_changed()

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

    async def async_set_skip_night(self, value: bool) -> None:
        self.skip_night = value
        await self._settings_changed()

    @property
    def control_mode(self) -> str:
        if self.controller.mode is Mode.MANUAL:
            return "Manuale"
        return "Automatico" if self.enabled else "Spento"

    async def async_set_control_mode(self, value: str) -> None:
        """Automatico: decide il sistema; Manuale: corrente fissa; Spento: ferma tutto."""
        if value not in CONTROL_MODES:
            raise ServiceValidationError(f"Modo di controllo sconosciuto: {value}")
        async with self._eval_lock:
            self.enabled = value != "Spento"
            self._last_stop_sent = None  # scelta esplicita: lo stop parte comunque
            inp = self._build_inputs(strict=False)
            if inp is None:
                raise ServiceValidationError("Wallbox non raggiungibile")
            was_manual = self.controller.mode is Mode.MANUAL
            decision = None
            if value == "Manuale":
                decision = self.controller.enter_manual(inp, self.manual_current_a)
            elif was_manual:
                decision = self.controller.exit_manual(inp)
            elif value == "Spento":
                decision = self.controller.evaluate(inp)
            if decision is not None:
                await self._handle(decision, inp)
            self._record_system("control_mode", f"Modo di controllo: {value}")
            self._persist()
            self._notify()
        if value != "Manuale":
            await self.async_evaluate()

    async def async_manual_start(self) -> None:
        """Pulsante «Avvia ricarica»: modo manuale e avvio alla corrente manuale."""
        await self.async_set_control_mode("Manuale")

    async def async_manual_stop(self) -> None:
        """Pulsante «Ferma ricarica»: ferma la ricarica e spegne la gestione automatica."""
        await self.async_set_control_mode("Spento")

    async def async_reboot_wallbox(self) -> None:
        if self.dry_run:
            self._record_system("reboot_skipped", "[DRY-RUN] avrei riavviato la wallbox")
            return
        assert self.driver is not None
        await self.driver.async_reboot()
        self._record_system("reboot", "Riavvio della wallbox richiesto")

    # ------------------------------------------------------------------ lettura sorgenti

    def _power_w(self, source: PowerSource) -> float | None:
        return read_power_w(self.hass, source)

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
        sun = self.hass.states.get(src.sun)
        sun_known = sun is not None and sun.state not in ("unknown", "unavailable")
        sun_up = bool(sun and sun.state == "above_horizon")
        values: dict[str, float | None] = {
            "production": self._power_w(src.production) if src.production else None,
            "meter": self._power_w(src.meter) if src.meter else None,
            "export": self._power_w(src.grid_export) if src.grid_export else None,
            "import": self._power_w(src.grid_import) if src.grid_import else None,
        }
        # il microinverter spesso risulta «non disponibile» di notte: senza sole produce 0 W
        if values["production"] is None and src.production and sun_known and not sun_up:
            values["production"] = 0.0
        labels = {
            "production": "produzione",
            "meter": "contatore",
            "export": "export",
            "import": "import",
        }
        missing = [labels[key] for key in REQUIRED_SOURCES[src.profile] if values[key] is None]
        if not sun_known:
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
            wallbox_w=wb.power_w,
            wallbox_connected=wb.connected,
            wallbox_charging=wb.charging,
            current_setpoint_a=setpoint,
            sun_up=sun_up,
            production_w=values["production"] or 0.0,
            meter_w=values["meter"] or 0.0,
            grid_export_w=values["export"] or 0.0,
            grid_import_w=values["import"] or 0.0,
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
            was_connected = self.wallbox.connected if self.wallbox else None
            self.wallbox, self.wallbox_ok = state, True
            now = dt_util.utcnow()
            self._update_session(state, now)
            self.wallbox_time = now
        await self.async_evaluate()
        if state.connected and was_connected is False:
            # auto tornata dopo la pianificazione serale: si rifà la notte con la batteria vera
            await self._maybe_replan()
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
                inp.production_w,
                inp.meter_w,
                inp.wallbox_w,
                self.cfg.estimator,
                export_w=inp.grid_export_w,
                import_w=inp.grid_import_w,
            )
            await self._check_pending_start(inp)
            decision = self.controller.evaluate(inp)
            await self._handle(decision, inp)
            self._track_start_status(decision)
            self._persist()
            self._notify()

    def _track_start_status(self, decision: Decision) -> None:
        """Memorizza il motivo dell'avvio e lo scrive nel registro quando cambia categoria."""
        self.start_status = decision.start_status
        if decision.start_status is None:
            return
        category, message = decision.start_status
        if category != self._start_category:
            self._start_category = category
            if category not in {"night", "active", "off", "ready"}:
                self._record_system("solar_waiting", message)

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
                if command.reason in REPEATED_STOPS and self._stop_without_news():
                    return
                self._last_stop_sent = dt_util.utcnow()
                note = await self.driver.async_stop()
                self._pending_start_deadline = None
                if note:
                    self._record_system("stop_fallback", note, "warning")
            elif command.kind is CommandKind.SET_CURRENT and command.current_a:
                await self.driver.async_set_current(command.current_a)
        except CannotConnect as err:
            self._record_system(
                "command_failed", f"Comando {command.kind.value} non riuscito: {err}", "warning"
            )
            return
        self._quick_poll = True
        self._schedule_poll(20)

    def _stop_without_news(self) -> bool:
        """Uno stop è già partito e la wallbox non ha più mandato dati: non se ne manda un altro.

        Quando la wallbox perde il collegamento, lo shadow continua a dire «in carica» e ogni
        nuovo stop la raggiunge appena torna online per pochi secondi, facendola cadere di
        nuovo (osservato il 19/12). Si riprova solo quando arrivano dati nuovi.
        """
        sent = self._last_stop_sent
        reported = self.wallbox.reported_at if self.wallbox else None
        expired = sent is not None and dt_util.utcnow() - sent >= STOP_HOLD_MAX
        if sent is None or reported is None or reported > sent or expired:
            self._stop_held = False
            return False
        if not self._stop_held:
            self._stop_held = True
            self._record_system(
                "stop_held",
                "Stop non ripetuto: la wallbox non ha mandato dati nuovi dall'ultimo comando",
                "warning",
            )
        return True

    # ------------------------------------------------------------------ ricarica notturna

    async def _telework_check(self, now: datetime) -> None:
        """Legge il calendario del telelavoro: il weekend lo gestisce la programmazione."""
        tomorrow = self._now() + timedelta(days=1)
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
        self.telework_tomorrow = events
        self._record_system(
            "telework", "Domani: telelavoro" if events else "Domani: nessun evento di telelavoro"
        )
        self._persist()
        self._notify()

    async def _night_plan(self, now: datetime, *, replan: bool = False) -> None:
        """Pianificazione serale (e ricalcolo se cambia qualcosa prima dell'avvio)."""
        current = self._now()
        self.night_decided_until = next_morning(current, self.cfg.night)
        again = " (ricalcolata)" if replan else ""
        if self.skip_night:
            self.skip_night = False
            self._clear_night_schedule()
            self._record_system("night_skipped", f"Ricarica notturna saltata su richiesta{again}")
            self._persist()
            self._notify()
            return
        battery = self._float_state(self.loaded.sources.car_battery)
        if battery is None:
            self._record_system(
                "night_plan_failed", "Batteria dell'auto non disponibile", "warning"
            )
            self._persist()
            return
        result = plan_night(current, battery, self.cfg.night, **self._day_choices())
        if result.plan is None:
            self._clear_night_schedule()
            reasons = {
                "not_scheduled": "domani non è un giorno in programma",
                "telework": "domani telelavoro",
                "vacation": "in ferie",
                "choice": "domani l'auto non serve",
                "battery_ok": "batteria sufficiente",
            }
            self._record_system(
                "night_not_needed", f"Nessuna ricarica notturna{again}: {reasons[result.reason]}"
            )
        else:
            note = (
                f", sotto la soglia di sicurezza del {self.cfg.night.safety_battery_pct:.0f}%"
                if result.reason == "safety"
                else ""
            )
            self._schedule_night(result.plan, f"{again}{note}")
        self._persist()
        self._notify()

    def _clear_night_schedule(self) -> None:
        if self._night_unsub:
            self._night_unsub()
            self._night_unsub = None
        self.night_plan_start = None

    def _schedule_night(self, plan: NightPlan, note: str = "") -> None:
        self._clear_night_schedule()
        self.night_plan_start = plan.start
        self._record_system(
            "night_planned",
            f"Ricarica notturna pianificata alle {dt_util.as_local(plan.start):%H:%M}{note} "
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
