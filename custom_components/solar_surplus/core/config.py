"""Parametri del core, con i valori attualmente in uso sull'impianto."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_WORK_DAYS = ["mon", "tue", "wed", "thu", "fri"]

PROFILES = ("net_abs", "house_signed", "grid_signed", "load_gross", "export_import")


@dataclass
class EstimatorConfig:
    profile: str = "net_abs"
    """Schema di misura dell'impianto (vedi estimator.Profile)."""
    invert_sign: bool = False
    """Contatori con segno: per default import positivo ed export negativo; True li inverte."""
    consumption_includes_wallbox: bool = False
    """Profilo load_gross: il consumo misurato comprende anche la wallbox."""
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
    """Ora predefinita in cui l'auto deve essere pronta."""
    days: list[str] = field(default_factory=lambda: list(DEFAULT_WORK_DAYS))
    """Giorni (mon..sun) in cui serve l'auto pronta: la sera prima si pianifica la notte."""
    day_ready_time: dict[str, str] = field(default_factory=dict)
    """Ora diversa da quella predefinita per singoli giorni, es. {'fri': '07:00'}."""
    margin_min: float = 30.0
    safety_battery_pct: float = 0.0
    """Sotto questa carica la notte si pianifica anche se domani l'auto non serve (0 = mai)."""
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
    stop_retry_delay_s: int = 10
    """Attesa prima di ripetere uno stop rifiutato dal cloud."""
    reboot_on_stop_failure: bool = True
    """Se lo stop viene rifiutato due volte, la wallbox si riavvia per interrompere la ricarica."""
    stop_reboot_cooldown_min: float = 30.0
    """Intervallo minimo tra due riavvii di emergenza (evita una wallbox che si riavvia in loop)."""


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


def _check_hhmm(value: Any, name: str) -> None:
    try:
        hours, minutes = str(value).split(":")[:2]
        if not (0 <= int(hours) <= 23 and 0 <= int(minutes) <= 59):
            raise ValueError
    except ValueError as err:
        raise ValueError(f"{name}: orario non valido {value!r} (usa HH:MM)") from err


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
    unknown_days = [d for d in n.days if d not in DAYS]
    if unknown_days or len(set(n.days)) != len(n.days):
        raise ValueError(f"night.days: giorni non validi {unknown_days or n.days} (usa {DAYS})")
    for day, value in n.day_ready_time.items():
        if day not in DAYS:
            raise ValueError(f"night.day_ready_time: giorno sconosciuto {day}")
        _check_hhmm(value, f"night.day_ready_time.{day}")
    _check_hhmm(n.ready_time, "night.ready_time")
    if not 0 <= n.safety_battery_pct <= 100:
        raise ValueError("night.safety_battery_pct deve essere tra 0 e 100")
    if cfg.estimator.profile not in PROFILES:
        raise ValueError(f"estimator.profile deve essere uno tra {', '.join(PROFILES)}")
    if cfg.estimator.min_load_w < 0 or cfg.estimator.min_production_w < 0:
        raise ValueError("estimator: valori negativi non ammessi")


def load_config(data: Mapping[str, Any] | None = None) -> Config:
    """Costruisce la configurazione partendo dai default e applicando `data`."""
    cfg = Config()
    if data:
        _merge(cfg, data, "")
    validate(cfg)
    return cfg
