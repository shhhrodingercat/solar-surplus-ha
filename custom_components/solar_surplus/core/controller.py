"""Macchina a stati della ricarica: porta della logica di [Wallbox] Evaluate.

Il controllore è puro: riceve una fotografia degli ingressi e restituisce i
comandi da inviare e le righe di log. Non invia nulla e non conosce il tempo
se non tramite ``Inputs.now``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import Config
from .estimator import Estimate, estimate
from .models import Command, CommandKind, Inputs, LogEntry, Mode


@dataclass
class Decision:
    mode: Mode
    commands: list[Command] = field(default_factory=list)
    logs: list[LogEntry] = field(default_factory=list)
    estimate: Estimate | None = None
    start_status: tuple[str, str] | None = None
    """(categoria, spiegazione) dell'avvio solare, valutata dopo la decisione."""


class Controller:
    def __init__(self, cfg: Config, mode: Mode = Mode.IDLE) -> None:
        self.cfg = cfg
        self.mode = mode
        self.stop_deadline: datetime | None = None
        self.last_stop: datetime | None = None
        self._unauthorized_until: datetime | None = None

    @property
    def stop_timer_active(self) -> bool:
        return self.stop_deadline is not None

    # ------------------------------------------------------------------ ingressi esterni

    def start_night(self, inp: Inputs) -> Decision:
        """Avvia la ricarica notturna (chiamato dal pianificatore)."""
        d = Decision(mode=self.mode)
        if self.mode is Mode.MANUAL:
            self._log(d, inp, "info", "night_skipped", "Notte saltata: modalità manuale attiva")
        elif not inp.wallbox_connected:
            self._log(d, inp, "warning", "night_skipped", "Notte saltata: auto non collegata")
        else:
            self.stop_deadline = None
            self.mode = Mode.NIGHT
            self._command(d, CommandKind.START, self.cfg.night.current_a, "night")
            self._log(
                d,
                inp,
                "info",
                "night_started",
                f"Ricarica notturna avviata a {self.cfg.night.current_a} A "
                f"(batteria {self._fmt_battery(inp)})",
            )
        d.mode = self.mode
        return d

    def enter_manual(self, inp: Inputs, current_a: int) -> Decision:
        d = Decision(mode=self.mode)
        self.stop_deadline = None
        self.mode = Mode.MANUAL
        self._command(d, CommandKind.START, current_a, "manual")
        self._log(d, inp, "info", "manual_started", f"Modalità manuale: ricarica a {current_a} A")
        d.mode = self.mode
        return d

    def exit_manual(self, inp: Inputs) -> Decision:
        d = Decision(mode=self.mode)
        if self.mode is Mode.MANUAL:
            self._stop(inp, d, "manual_exit", "Uscita dalla modalità manuale: ricarica fermata")
        d.mode = self.mode
        return d

    def reset(self, inp: Inputs, code: str, message: str) -> Decision:
        """Riporta il controllore a idle senza inviare comandi (es. avvio non riuscito)."""
        d = Decision(mode=self.mode)
        self.mode = Mode.IDLE
        self.stop_deadline = None
        self.last_stop = inp.now
        self._log(d, inp, "warning", code, message)
        d.mode = self.mode
        return d

    def restore(
        self, mode: Mode, stop_deadline: datetime | None, last_stop: datetime | None
    ) -> None:
        """Ripristina lo stato salvato (riavvio di Home Assistant a sessione in corso)."""
        self.mode = mode
        self.stop_deadline = stop_deadline
        self.last_stop = last_stop

    # ------------------------------------------------------------------ valutazione

    def evaluate(self, inp: Inputs) -> Decision:
        d = Decision(mode=self.mode)
        est = estimate(
            inp.production_w,
            inp.meter_w,
            inp.wallbox_w,
            self.cfg.estimator,
            export_w=inp.grid_export_w,
            import_w=inp.grid_import_w,
        )
        d.estimate = est
        self._run(inp, est, d)
        d.mode = self.mode
        d.start_status = self.start_status(inp, est)
        return d

    def _run(self, inp: Inputs, est: Estimate, d: Decision) -> None:
        # 1. gestione disabilitata (la modalità manuale non viene toccata)
        if not inp.enabled and self.mode is not Mode.MANUAL:
            if self.mode is not Mode.IDLE:
                self._stop(inp, d, "disabled", "Sessione terminata: gestione spenta")
            elif inp.wallbox_charging and not inp.shadow and self._unauthorized_allowed(inp):
                self._stop(inp, d, "disabled", "Ricarica fermata: gestione spenta")
                self._unauthorized_until = inp.now + timedelta(
                    minutes=self.cfg.wallbox.unauthorized_stop_throttle_min
                )
            return

        # 2. manuale: nessun automatismo
        if self.mode is Mode.MANUAL:
            return

        # 3. auto scollegata
        if not inp.wallbox_connected and self.mode is not Mode.IDLE:
            self._stop(inp, d, "disconnected", "Sessione terminata: auto scollegata")
            return

        # 4. avvio solare e blocco della ricarica non autorizzata (solo da idle)
        if self.mode is Mode.IDLE:
            if self._can_start_solar(inp, est):
                self.mode = Mode.SOLAR
                self.stop_deadline = None
                self._command(d, CommandKind.START, self.cfg.solar.base_current_a, "solar_start")
                self._log(
                    d,
                    inp,
                    "info",
                    "solar_started",
                    f"Ricarica solare avviata a {self.cfg.solar.base_current_a} A "
                    f"(export {est.export_w:.0f} W)",
                )
            elif inp.wallbox_charging and not inp.shadow and self._unauthorized_allowed(inp):
                self._command(d, CommandKind.STOP, None, "unauthorized")
                self._log(
                    d,
                    inp,
                    "warning",
                    "unauthorized_charge",
                    "Ricarica non autorizzata bloccata: sistema in idle",
                )
                self._unauthorized_until = inp.now + timedelta(
                    minutes=self.cfg.wallbox.unauthorized_stop_throttle_min
                )
            return

        # 5. gestione solare
        if self.mode is Mode.SOLAR:
            self._manage_solar(inp, est, d)
            return

        # 6. notte: si ferma al raggiungimento della batteria minima
        if self.mode is Mode.NIGHT:
            target = self.cfg.night.min_battery_pct
            if inp.car_battery_pct is not None and inp.car_battery_pct >= target:
                self._stop(
                    inp,
                    d,
                    "night_done",
                    f"Ricarica notturna terminata: batteria al {inp.car_battery_pct:.0f}% "
                    f"(target {target:.0f}%)",
                )

    # ------------------------------------------------------------------ solare

    def _can_start_solar(self, inp: Inputs, est: Estimate) -> bool:
        return self.start_status(inp, est)[0] == "ready"

    def start_status(self, inp: Inputs, est: Estimate) -> tuple[str, str]:
        """Perché la ricarica solare parte o non parte, in una categoria e una frase.

        Categorie: active, off, not_connected, charging, night, low_forecast, pause,
        export_low, ready.
        """
        s = self.cfg.solar
        if self.mode is not Mode.IDLE:
            return "active", f"Modalità {self.mode.value} in corso"
        if not inp.enabled:
            return "off", "Gestione spenta: la ricarica solare non parte"
        if not inp.wallbox_connected:
            return "not_connected", "Auto non collegata"
        if inp.wallbox_charging:
            return "charging", "La wallbox sta già caricando"
        if not inp.sun_up:
            return "night", "Il sole è sotto l'orizzonte"
        if (
            s.min_remaining_production_kwh is not None
            and inp.remaining_production_kwh is not None
            and inp.remaining_production_kwh <= s.min_remaining_production_kwh
        ):
            return (
                "low_forecast",
                f"Produzione residua prevista {inp.remaining_production_kwh:.1f} kWh: "
                f"servono più di {s.min_remaining_production_kwh:.1f} kWh",
            )
        if self.last_stop is not None and s.min_idle_after_stop_min > 0:
            left = timedelta(minutes=s.min_idle_after_stop_min) - (inp.now - self.last_stop)
            if left > timedelta(0):
                return (
                    "pause",
                    f"In pausa dopo uno stop (ancora {left.total_seconds() / 60:.0f} min)",
                )
        if est.export_w <= s.start_export_w:
            return (
                "export_low",
                f"In attesa: export {est.export_w:.0f} W, servono più di {s.start_export_w:.0f} W "
                f"(surplus lordo {est.gross_surplus_w:.0f} W, consumo casa stimato "
                f"{est.house_load_w:.0f} W)",
            )
        return "ready", "Condizioni soddisfatte: parte alla prossima valutazione"

    def _manage_solar(self, inp: Inputs, est: Estimate, d: Decision) -> None:
        s = self.cfg.solar
        if not inp.sun_up:
            self._stop(inp, d, "sunset", "Sessione solare terminata: tramonto")
            return

        if est.export_w > s.boost_export_w:
            self._cancel_timer(inp, d)
            self._set_current(
                inp,
                d,
                s.boost_current_a,
                f"Corrente aumentata a {s.boost_current_a} A (export {est.export_w:.0f} W)",
            )
        elif est.import_w < s.stop_import_w:
            self._cancel_timer(inp, d)
            self._set_current(
                inp,
                d,
                s.base_current_a,
                f"Corrente a {s.base_current_a} A (import {est.import_w:.0f} W)",
            )
        elif self.stop_deadline is None:
            self.stop_deadline = inp.now + timedelta(minutes=s.stop_delay_min)
            self._log(
                d,
                inp,
                "info",
                "stop_timer_started",
                f"Timer di stop avviato (import {est.import_w:.0f} W, "
                f"soglia {s.stop_import_w:.0f} W, {s.stop_delay_min:.0f} min)",
            )
        elif inp.now >= self.stop_deadline:
            self._stop(
                inp,
                d,
                "stop_timer",
                f"Sessione solare terminata: import {est.import_w:.0f} W oltre la soglia "
                f"per {s.stop_delay_min:.0f} min",
            )

    # ------------------------------------------------------------------ utilità

    def _unauthorized_allowed(self, inp: Inputs) -> bool:
        return self._unauthorized_until is None or inp.now >= self._unauthorized_until

    def _cancel_timer(self, inp: Inputs, d: Decision) -> None:
        if self.stop_deadline is not None:
            self.stop_deadline = None
            self._log(d, inp, "info", "stop_timer_cancelled", "Timer di stop annullato")

    def _set_current(self, inp: Inputs, d: Decision, amps: int, message: str) -> None:
        if inp.current_setpoint_a != amps:
            self._command(d, CommandKind.SET_CURRENT, amps, "current")
            self._log(d, inp, "info", "current_changed", message)

    def _stop(self, inp: Inputs, d: Decision, code: str, message: str) -> None:
        self._command(d, CommandKind.STOP, None, code)
        self.mode = Mode.IDLE
        self.stop_deadline = None
        self.last_stop = inp.now
        self._log(d, inp, "info", code, message)

    @staticmethod
    def _command(d: Decision, kind: CommandKind, amps: int | None, reason: str) -> None:
        d.commands.append(Command(kind=kind, current_a=amps, reason=reason))

    @staticmethod
    def _log(d: Decision, inp: Inputs, level: str, code: str, message: str) -> None:
        d.logs.append(LogEntry(time=inp.now, level=level, code=code, message=message))

    @staticmethod
    def _fmt_battery(inp: Inputs) -> str:
        return "n/d" if inp.car_battery_pct is None else f"{inp.car_battery_pct:.0f}%"
