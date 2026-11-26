"""Pianificazione della ricarica notturna."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from .config import NightConfig


@dataclass(frozen=True)
class NightPlan:
    start: datetime
    ready: datetime
    energy_kwh: float
    duration_h: float
    clamped: bool
    """Vero se l'avvio calcolato era già passato ed è stato portato a 'adesso'."""


def _parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")[:2]
    return time(int(hours), int(minutes))


def plan_night_start(
    now: datetime,
    battery_pct: float,
    cfg: NightConfig,
    *,
    telework_tomorrow: bool = False,
) -> NightPlan | None:
    """Calcola quando far partire la ricarica per essere pronti all'ora indicata.

    Restituisce None se domani non serve (telelavoro o weekend) o se la batteria
    è già sopra il minimo. Differenze rispetto alla vecchia automazione: la
    capacità, la tensione e le fasi sono parametri, e un orario già passato viene
    portato a 'adesso' invece di non scattare mai.
    """
    if telework_tomorrow or battery_pct >= cfg.min_battery_pct:
        return None

    energy_kwh = cfg.battery_capacity_kwh * (cfg.min_battery_pct - battery_pct) / 100
    power_kw = cfg.current_a * cfg.voltage_v * cfg.phases / 1000
    duration_h = energy_kwh / power_kw

    ready_t = _parse_hhmm(cfg.ready_time)
    ready = now.replace(hour=ready_t.hour, minute=ready_t.minute, second=0, microsecond=0)
    if ready <= now:
        ready += timedelta(days=1)

    start = ready - timedelta(hours=duration_h) - timedelta(minutes=cfg.margin_min)
    clamped = start < now
    if clamped:
        start = now
    return NightPlan(
        start=start, ready=ready, energy_kwh=energy_kwh, duration_h=duration_h, clamped=clamped
    )
