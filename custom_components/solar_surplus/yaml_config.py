"""Lettura e validazione del file YAML di configurazione.

Il file contiene la struttura (sorgenti, intervalli) e i valori predefiniti dei
parametri del core. I parametri numerici possono poi essere modificati dalle entità
dell'integrazione: il YAML resta il riferimento per il ripristino.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .core import Config, load_config


class ConfigError(Exception):
    """Configurazione YAML non valida."""


@dataclass(frozen=True)
class PowerSource:
    entity_id: str
    scale: float | None = None
    """Fattore per portare la lettura in W; None = ricavato dall'unità del sensore."""


@dataclass(frozen=True)
class Sources:
    production: PowerSource
    meter: PowerSource
    sun: str = "sun.sun"
    car_battery: str | None = None
    remaining_production: str | None = None
    telework_calendar: str | None = None


@dataclass(frozen=True)
class DriverOptions:
    poll_idle_s: int = 300
    poll_active_s: int = 60
    evaluate_s: int = 60
    start_confirm_s: int = 180
    """Tempo oltre la latenza di avvio dopo cui un avvio non riuscito viene dichiarato."""


@dataclass(frozen=True)
class LoadedConfig:
    core: Config
    core_raw: dict[str, Any]
    sources: Sources
    driver: DriverOptions = field(default_factory=DriverOptions)


CORE_SECTIONS = {"estimator", "solar", "night", "wallbox"}
TOP_LEVEL = CORE_SECTIONS | {"sources", "driver"}


def _power_source(raw: Any, name: str) -> PowerSource:
    if isinstance(raw, str):
        return PowerSource(raw)
    if isinstance(raw, dict) and isinstance(raw.get("entity_id"), str):
        extra = set(raw) - {"entity_id", "scale"}
        if extra:
            raise ConfigError(f"sources.{name}: chiavi sconosciute {sorted(extra)}")
        scale = raw.get("scale")
        if scale is not None and not isinstance(scale, int | float):
            raise ConfigError(f"sources.{name}.scale deve essere un numero")
        return PowerSource(raw["entity_id"], float(scale) if scale is not None else None)
    raise ConfigError(f"sources.{name}: indicare l'entità (stringa o entity_id/scale)")


def _optional_entity(raw: dict[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise ConfigError(f"sources.{key} deve essere un'entità")
    return value


SOURCE_KEYS = (
    "production",
    "meter",
    "sun",
    "car_battery",
    "remaining_production",
    "telework_calendar",
)


def build_sources(raw_sources: Any) -> Sources:
    """Costruisce le sorgenti da una mappa (file YAML o voce di configurazione)."""
    if not isinstance(raw_sources, dict):
        raise ConfigError("Manca la sezione 'sources'")
    extra = set(raw_sources) - set(SOURCE_KEYS)
    if extra:
        raise ConfigError(f"sources: chiavi sconosciute {sorted(extra)}")
    for required in ("production", "meter"):
        if required not in raw_sources:
            raise ConfigError(f"sources.{required} è obbligatorio")
    return Sources(
        production=_power_source(raw_sources["production"], "production"),
        meter=_power_source(raw_sources["meter"], "meter"),
        sun=raw_sources.get("sun") or "sun.sun",
        car_battery=_optional_entity(raw_sources, "car_battery"),
        remaining_production=_optional_entity(raw_sources, "remaining_production"),
        telework_calendar=_optional_entity(raw_sources, "telework_calendar"),
    )


def parse_config(data: Any, fallback_sources: Sources | None = None) -> LoadedConfig:
    """Interpreta il contenuto del file YAML.

    Con `fallback_sources` (le sorgenti scelte nel config flow) il file è facoltativo e la
    sezione `sources` può mancare: se presente, ha la precedenza.
    """
    if data is None and fallback_sources is not None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError("Il file di configurazione deve contenere una mappa")
    unknown = set(data) - TOP_LEVEL
    if unknown:
        raise ConfigError(f"Sezioni sconosciute: {sorted(unknown)}")

    if "sources" in data:
        sources = build_sources(data["sources"])
    elif fallback_sources is not None:
        sources = fallback_sources
    else:
        raise ConfigError("Manca la sezione 'sources'")

    raw_driver = data.get("driver") or {}
    if not isinstance(raw_driver, dict):
        raise ConfigError("'driver' deve essere una mappa")
    try:
        driver = DriverOptions(**raw_driver)
    except TypeError as err:
        raise ConfigError(f"driver: {err}") from err
    if min(driver.poll_idle_s, driver.poll_active_s, driver.evaluate_s) < 10:
        raise ConfigError("driver: gli intervalli devono essere di almeno 10 secondi")

    core_raw = {key: data[key] for key in CORE_SECTIONS if key in data}
    try:
        core = load_config(core_raw)
    except ValueError as err:
        raise ConfigError(str(err)) from err
    return LoadedConfig(core=core, core_raw=core_raw, sources=sources, driver=driver)


def load_yaml_config(
    path: str | Path | None, fallback_sources: Sources | None = None
) -> LoadedConfig:
    """Legge il file facoltativo (operazione bloccante, da eseguire in un executor).

    Senza percorso si usano i valori predefiniti e le sorgenti del config flow.
    """
    if not path:
        return parse_config({}, fallback_sources)
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except FileNotFoundError as err:
        raise ConfigError(f"File di configurazione non trovato: {path}") from err
    except yaml.YAMLError as err:
        raise ConfigError(f"YAML non valido in {path}: {err}") from err
    return parse_config(data, fallback_sources)
