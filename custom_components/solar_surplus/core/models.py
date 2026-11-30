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
    """Fotografia degli ingressi a un dato istante.

    Quali misure servono dipende dal profilo (`estimator.profile`): produzione, lettura del
    contatore, oppure export e import al punto di consegna. Le altre restano a zero.
    """

    now: datetime
    wallbox_w: float
    """Potenza assorbita dalla wallbox (W)."""
    wallbox_connected: bool
    wallbox_charging: bool
    current_setpoint_a: int
    sun_up: bool
    production_w: float = 0.0
    """Potenza prodotta (W)."""
    meter_w: float = 0.0
    """Lettura del contatore (W): valore assoluto, con segno o consumo lordo, secondo il profilo."""
    grid_export_w: float = 0.0
    """Export al punto di consegna (W), profilo export_import."""
    grid_import_w: float = 0.0
    """Import al punto di consegna (W), profilo export_import."""
    enabled: bool = True
    car_battery_pct: float | None = None
    remaining_production_kwh: float | None = None
    shadow: bool = False
    """Dry-run: il sistema reale è governato da altro, la ricarica non autorizzata non si valuta."""
