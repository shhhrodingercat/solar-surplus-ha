"""Tipi di base condivisi dal core."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Mode(StrEnum):
    """Modalità attiva del controllore."""

    IDLE = "idle"
    SOLAR = "solar"
    NIGHT = "night"
    MANUAL = "manual"


class CommandKind(StrEnum):
    START = "start"
    STOP = "stop"
    SET_CURRENT = "set_current"


@dataclass(frozen=True)
class Command:
    """Comando da inviare alla wallbox (o da simulare in dry-run)."""

    kind: CommandKind
    current_a: int | None = None
    reason: str = ""


@dataclass(frozen=True)
class LogEntry:
    """Una decisione o un evento, con il motivo."""

    time: datetime
    level: str
    code: str
    message: str


@dataclass(frozen=True)
class Inputs:
    """Fotografia degli ingressi a un dato istante."""

    now: datetime
    production_w: float
    """Potenza prodotta dal microinverter (W)."""
    net_meter_w: float
    """Lettura del contatore sulla linea A (W), non direzionale: valore assoluto."""
    wallbox_w: float
    """Potenza assorbita dalla wallbox, linea B (W)."""
    wallbox_connected: bool
    wallbox_charging: bool
    current_setpoint_a: int
    sun_up: bool
    enabled: bool = True
    car_battery_pct: float | None = None
    remaining_production_kwh: float | None = None
    shadow: bool = False
    """Dry-run: il sistema reale è governato da altro, la ricarica non autorizzata non si valuta."""
