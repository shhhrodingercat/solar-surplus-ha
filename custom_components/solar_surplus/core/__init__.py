"""Logica pura di Solar Surplus: nessuna dipendenza da Home Assistant.

Tutto il modulo usa solo la libreria standard e import relativi, così può essere
caricato sia dall'integrazione sia dagli strumenti da riga di comando e dai test.
"""

from .config import (
    Config,
    EstimatorConfig,
    NightConfig,
    SolarConfig,
    WallboxConfig,
    load_config,
)
from .controller import Controller, Decision
from .estimator import Estimate, estimate, legacy_estimate
from .models import Command, CommandKind, Inputs, LogEntry, Mode
from .night import NightPlan, plan_night_start
from .replay import ReplayConfig, ReplayResult, format_report, load_history, run_replay

__all__ = [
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
    "ReplayConfig",
    "ReplayResult",
    "SolarConfig",
    "WallboxConfig",
    "estimate",
    "format_report",
    "legacy_estimate",
    "load_config",
    "load_history",
    "plan_night_start",
    "run_replay",
]
