"""Pianificazione della ricarica notturna con programmazione settimanale."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .config import DAYS, NightConfig


@dataclass(frozen=True)
class NightPlan:
    start: datetime
    ready: datetime
    energy_kwh: float
    duration_h: float
    clamped: bool
    """Vero se l'avvio calcolato era già passato ed è stato portato a 'adesso'."""


@dataclass(frozen=True)
class NightResult:
    plan: NightPlan | None
    reason: str
    """'planned', 'safety' (pianificata sotto la soglia di sicurezza), 'not_scheduled' (giorno non
    in programma), 'telework', 'vacation', 'choice' (scelto «non serve») o 'battery_ok'."""
    ready: datetime | None = None
    """Prossima ora in cui l'auto deve essere pronta (None se nessuna)."""


def _parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")[:2]
    return time(int(hours), int(minutes))


def day_key(day: date) -> str:
    return DAYS[day.weekday()]


def ready_time_for(cfg: NightConfig, key: str) -> str:
    """Ora in cui l'auto deve essere pronta nel giorno `key`: specifica o predefinita."""
    return cfg.day_ready_time.get(key, cfg.ready_time)


def ready_at(now: datetime, cfg: NightConfig, day: date) -> datetime:
    """Istante in cui l'auto deve essere pronta nel giorno `day` (nel fuso di `now`)."""
    ready_t = _parse_hhmm(ready_time_for(cfg, day_key(day)))
    return now.replace(
        year=day.year,
        month=day.month,
        day=day.day,
        hour=ready_t.hour,
        minute=ready_t.minute,
        second=0,
        microsecond=0,
    )


def next_morning(now: datetime, cfg: NightConfig) -> datetime:
    """Prossimo «mattino» a cui si riferisce la notte: oggi se l'ora è ancora davanti, se no domani.

    Non guarda la programmazione: serve a dire di quale giorno parla «domani serve l'auto».
    """
    today = ready_at(now, cfg, now.date())
    if today > now:
        return today
    return ready_at(now, cfg, now.date() + timedelta(days=1))


def day_need(
    day: date,
    cfg: NightConfig,
    *,
    tomorrow: date,
    telework_tomorrow: bool = False,
    vacation_until: date | None = None,
    choice: tuple[date, bool] | None = None,
) -> tuple[bool, str]:
    """Serve l'auto pronta nel giorno `day`? Restituisce (serve, motivo).

    Ordine: la scelta esplicita per quel giorno vince su tutto; poi le ferie (tutti i giorni prima
    di `vacation_until`), la programmazione settimanale e il telelavoro (solo domani).
    Motivi: 'choice', 'vacation', 'telework', 'not_scheduled', 'scheduled'.
    """
    if choice is not None and choice[0] == day:
        return choice[1], "choice"
    if vacation_until is not None and day < vacation_until:
        return False, "vacation"
    if day_key(day) not in cfg.days:
        return False, "not_scheduled"
    if telework_tomorrow and day == tomorrow:
        return False, "telework"
    return True, "scheduled"


def next_ready(
    now: datetime,
    cfg: NightConfig,
    *,
    telework_tomorrow: bool = False,
    vacation_until: date | None = None,
    choice: tuple[date, bool] | None = None,
) -> datetime | None:
    """Prossima ora a cui l'auto deve essere pronta: oggi (se ancora in futuro) o domani.

    Si guarda al massimo il giorno dopo, perché la pianificazione si ripete ogni sera con la
    batteria aggiornata. Un giorno è escluso se non serve (vedi `day_need`).
    """
    tomorrow = now.date() + timedelta(days=1)
    for offset in (0, 1):
        day = now.date() + timedelta(days=offset)
        need, _ = day_need(
            day,
            cfg,
            tomorrow=tomorrow,
            telework_tomorrow=telework_tomorrow,
            vacation_until=vacation_until,
            choice=choice,
        )
        if not need:
            continue
        ready = ready_at(now, cfg, day)
        if ready > now:
            return ready
    return None


def _make_plan(now: datetime, battery_pct: float, cfg: NightConfig, ready: datetime) -> NightPlan:
    target = max(cfg.min_battery_pct, cfg.safety_battery_pct)
    energy_kwh = cfg.battery_capacity_kwh * (target - battery_pct) / 100
    power_kw = cfg.current_a * cfg.voltage_v * cfg.phases / 1000
    duration_h = energy_kwh / power_kw
    start = ready - timedelta(hours=duration_h) - timedelta(minutes=cfg.margin_min)
    clamped = start < now
    if clamped:
        start = now
    return NightPlan(
        start=start, ready=ready, energy_kwh=energy_kwh, duration_h=duration_h, clamped=clamped
    )


def plan_night(
    now: datetime,
    battery_pct: float,
    cfg: NightConfig,
    *,
    telework_tomorrow: bool = False,
    vacation_until: date | None = None,
    choice: tuple[date, bool] | None = None,
) -> NightResult:
    """Calcola quando far partire la ricarica per essere pronti all'ora del giorno che serve.

    Se nessun mattino serve ma la batteria è sotto la soglia di sicurezza
    (`safety_battery_pct`, 0 = disattivata), si carica comunque per il prossimo mattino:
    motivo 'safety'.
    """
    ready = next_ready(
        now,
        cfg,
        telework_tomorrow=telework_tomorrow,
        vacation_until=vacation_until,
        choice=choice,
    )
    if ready is None:
        morning = next_morning(now, cfg)
        if cfg.safety_battery_pct > 0 and battery_pct < cfg.safety_battery_pct:
            return NightResult(_make_plan(now, battery_pct, cfg, morning), "safety", morning)
        _, reason = day_need(
            morning.date(),
            cfg,
            tomorrow=now.date() + timedelta(days=1),
            telework_tomorrow=telework_tomorrow,
            vacation_until=vacation_until,
            choice=choice,
        )
        scheduled = next_ready(now, cfg)
        if reason == "scheduled":  # il mattino serve, ma la sua ora è già passata
            reason = "not_scheduled"
        return NightResult(None, reason, scheduled)
    if battery_pct >= cfg.min_battery_pct:
        return NightResult(None, "battery_ok", ready)
    return NightResult(_make_plan(now, battery_pct, cfg, ready), "planned", ready)


def plan_night_start(
    now: datetime,
    battery_pct: float,
    cfg: NightConfig,
    *,
    telework_tomorrow: bool = False,
) -> NightPlan | None:
    """Come `plan_night`, ma restituisce solo il piano (None se non serve)."""
    return plan_night(now, battery_pct, cfg, telework_tomorrow=telework_tomorrow).plan
