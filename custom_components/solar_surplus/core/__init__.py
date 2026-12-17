"""Logica pura di Solar Surplus: nessuna dipendenza da Home Assistant.

Tutto il modulo usa solo la libreria standard e import relativi, così può essere
caricato sia dall'integrazione sia dagli strumenti da riga di comando e dai test.
"""

from .config import (
    DAYS,
    Config,
    EstimatorConfig,
    NightConfig,
    SolarConfig,
    WallboxConfig,
    load_config,
)
from .controller import Controller, Decision
from .estimator import Estimate, Profile, estimate, legacy_estimate
from .models import Command, CommandKind, Inputs, LogEntry, Mode
from .night import (
    NightPlan,
    NightResult,
    day_need,
    next_morning,
    next_ready,
    plan_night,
    plan_night_start,
    ready_time_for,
)
from .replay import ReplayConfig, ReplayResult, format_report, load_history, run_replay

__all__ = [
    "DAYS",
    "Command",
    "CommandKind",
    "Config",
    "Controller",
    "Decision",
    "Estimate",
    "EstimatorConfig",
    "Inputs",
    "LogEntry",
    "Mode",
    "NightConfig",
    "NightPlan",
    "NightResult",
    "Profile",
    "ReplayConfig",
    "ReplayResult",
    "SolarConfig",
    "WallboxConfig",
    "day_need",
    "estimate",
    "next_morning",
    "next_ready",
    "plan_night",
    "ready_time_for",
    "format_report",
    "legacy_estimate",
    "load_config",
    "load_history",
    "plan_night_start",
    "run_replay",
]
