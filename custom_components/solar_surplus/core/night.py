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
    """'planned', 'not_scheduled' (giorno non in programma), 'telework' o 'battery_ok'."""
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


def next_ready(
    now: datetime, cfg: NightConfig, *, telework_tomorrow: bool = False
) -> datetime | None:
    """Prossima ora a cui l'auto deve essere pronta: oggi (se ancora in futuro) o domani.

    Si guarda al massimo il giorno dopo, perché la pianificazione si ripete ogni sera con la
    batteria aggiornata. Domani è escluso se non è in programma o se è un giorno di telelavoro.
    """
    tomorrow = now.date() + timedelta(days=1)
    for offset in (0, 1):
        day = now.date() + timedelta(days=offset)
        key = day_key(day)
        if key not in cfg.days:
            continue
        if telework_tomorrow and day == tomorrow:
            continue
        ready_t = _parse_hhmm(ready_time_for(cfg, key))
        ready = now.replace(
            year=day.year,
            month=day.month,
            day=day.day,
            hour=ready_t.hour,
            minute=ready_t.minute,
            second=0,
            microsecond=0,
        )
        if ready > now:
            return ready
    return None


def plan_night(
    now: datetime,
    battery_pct: float,
    cfg: NightConfig,
    *,
    telework_tomorrow: bool = False,
) -> NightResult:
    """Calcola quando far partire la ricarica per essere pronti all'ora del giorno in programma."""
    ready = next_ready(now, cfg, telework_tomorrow=telework_tomorrow)
    if ready is None:
        scheduled = next_ready(now, cfg, telework_tomorrow=False)
        return NightResult(None, "telework" if scheduled else "not_scheduled", scheduled)
    if battery_pct >= cfg.min_battery_pct:
        return NightResult(None, "battery_ok", ready)

    energy_kwh = cfg.battery_capacity_kwh * (cfg.min_battery_pct - battery_pct) / 100
    power_kw = cfg.current_a * cfg.voltage_v * cfg.phases / 1000
    duration_h = energy_kwh / power_kw
    start = ready - timedelta(hours=duration_h) - timedelta(minutes=cfg.margin_min)
    clamped = start < now
    if clamped:
        start = now
    plan = NightPlan(
        start=start, ready=ready, energy_kwh=energy_kwh, duration_h=duration_h, clamped=clamped
    )
    return NightResult(plan, "planned", ready)


def plan_night_start(
    now: datetime,
    battery_pct: float,
    cfg: NightConfig,
    *,
    telework_tomorrow: bool = False,
) -> NightPlan | None:
    """Come `plan_night`, ma restituisce solo il piano (None se non serve)."""
    return plan_night(now, battery_pct, cfg, telework_tomorrow=telework_tomorrow).plan
