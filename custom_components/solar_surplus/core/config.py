"""Parametri del core, con i valori attualmente in uso sull'impianto."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any


@dataclass
class EstimatorConfig:
    min_production_w: float = 30.0
    """Sotto questa produzione il segno del flusso è noto: si sta importando."""
    min_load_w: float = 90.0
    """Consumo minimo plausibile della casa (consumo base notturno)."""


@dataclass
class SolarConfig:
    start_export_w: float = 300.0
    """Export al punto di consegna sopra cui parte la ricarica solare."""
    stop_import_w: float = 800.0
    """Import al punto di consegna oltre cui scatta il timer di stop."""
    boost_export_w: float = 1200.0
    """Export sopra cui la corrente sale al valore di boost."""
    stop_delay_min: float = 60.0
    base_current_a: int = 6
    boost_current_a: int = 7
    min_remaining_production_kwh: float | None = None
    """Produzione residua prevista oggi sotto cui non si avvia (None = ignora)."""
    min_idle_after_stop_min: float = 0.0
    """Pausa minima dopo uno stop prima di un nuovo avvio (0 = come oggi)."""


@dataclass
class NightConfig:
    min_battery_pct: float = 45.0
    battery_capacity_kwh: float = 40.0
    current_a: int = 10
    voltage_v: float = 230.0
    phases: int = 1
    ready_time: str = "07:30"
    margin_min: float = 30.0
    telework_check_time: str = "20:00"
    plan_time: str = "21:00"


@dataclass
class WallboxConfig:
    min_current_a: int = 6
    max_current_a: int = 16
    watts_per_amp: float = 200.0
    """Potenza misurata per ampere (6 A = 1200 W sull'impianto reale)."""
    reboot_before_start: bool = True
    reboot_delay_s: int = 120
    start_command_delay_s: int = 30
    stop_latency_s: int = 30
    unauthorized_stop_throttle_min: float = 5.0


@dataclass
class Config:
    estimator: EstimatorConfig = field(default_factory=EstimatorConfig)
    solar: SolarConfig = field(default_factory=SolarConfig)
    night: NightConfig = field(default_factory=NightConfig)
    wallbox: WallboxConfig = field(default_factory=WallboxConfig)


def _merge(obj: Any, data: Mapping[str, Any], path: str) -> None:
    names = {f.name for f in fields(obj)}
    for key, value in data.items():
        if key not in names:
            raise ValueError(f"Parametro sconosciuto: {path}{key}")
        current = getattr(obj, key)
        if is_dataclass(current):
            if not isinstance(value, Mapping):
                raise ValueError(f"{path}{key} deve essere una sezione")
            _merge(current, value, f"{path}{key}.")
        else:
            setattr(obj, key, value)


def validate(cfg: Config) -> None:
    s, w, n = cfg.solar, cfg.wallbox, cfg.night
    if s.stop_import_w <= 0:
        raise ValueError("solar.stop_import_w deve essere positivo")
    if s.start_export_w < 0 or s.boost_export_w < 0:
        raise ValueError("le soglie di export non possono essere negative")
    if not w.min_current_a <= s.base_current_a <= s.boost_current_a <= w.max_current_a:
        raise ValueError("correnti incoerenti: min <= base <= boost <= max")
    if not w.min_current_a <= n.current_a <= w.max_current_a:
        raise ValueError("night.current_a fuori dai limiti della wallbox")
    if n.phases not in (1, 3):
        raise ValueError("night.phases deve essere 1 o 3")
    if cfg.estimator.min_load_w < 0 or cfg.estimator.min_production_w < 0:
        raise ValueError("estimator: valori negativi non ammessi")


def load_config(data: Mapping[str, Any] | None = None) -> Config:
    """Costruisce la configurazione partendo dai default e applicando `data`."""
    cfg = Config()
    if data:
        _merge(cfg, data, "")
    validate(cfg)
    return cfg
