"""Elenco dei parametri modificabili dall'interfaccia."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NumberSpec:
    key: str
    """Percorso nel core (es. 'solar.start_export_w'), oppure una chiave dell'adattatore."""
    name: str
    minimum: float
    maximum: float
    step: float
    unit: str | None = None
    icon: str | None = None
    slider: bool = False
    """Mostrato come cursore invece che come casella numerica."""
    config: bool = True
    """Nella sezione Configurazione del dispositivo (False = tra i controlli principali)."""


NUMBER_SPECS: tuple[NumberSpec, ...] = (
    NumberSpec(
        "solar.start_export_w", "Avvio solare (export)", 0, 5000, 50, "W", "mdi:solar-power"
    ),
    NumberSpec(
        "solar.stop_import_w",
        "Stop solare (import)",
        0,
        5000,
        50,
        "W",
        "mdi:transmission-tower-import",
    ),
    NumberSpec(
        "solar.boost_export_w", "Salita di corrente (export)", 0, 5000, 50, "W", "mdi:flash"
    ),
    NumberSpec("solar.stop_delay_min", "Ritardo timer di stop", 1, 240, 1, "min", "mdi:timer-sand"),
    NumberSpec(
        "solar.min_idle_after_stop_min", "Pausa dopo uno stop", 0, 240, 1, "min", "mdi:timer-pause"
    ),
    NumberSpec("solar.base_current_a", "Corrente solare base", 6, 16, 1, "A", "mdi:current-ac"),
    NumberSpec("solar.boost_current_a", "Corrente solare alta", 6, 16, 1, "A", "mdi:current-ac"),
    NumberSpec(
        "night.min_battery_pct", "Batteria minima notte", 0, 100, 1, "%", "mdi:battery-charging-50"
    ),
    NumberSpec(
        "night.battery_capacity_kwh", "Capacità batteria auto", 10, 150, 1, "kWh", "mdi:car-battery"
    ),
    NumberSpec(
        "night.safety_battery_pct",
        "Batteria di sicurezza",
        0,
        100,
        5,
        "%",
        "mdi:battery-alert-variant-outline",
    ),
    NumberSpec("night.current_a", "Corrente notte", 6, 16, 1, "A", "mdi:current-ac"),
    NumberSpec("night.margin_min", "Margine notte", 0, 180, 5, "min", "mdi:clock-alert-outline"),
    NumberSpec(
        "estimator.min_load_w", "Consumo minimo casa", 0, 1000, 10, "W", "mdi:home-lightning-bolt"
    ),
    NumberSpec(
        "manual_current_a",
        "Corrente manuale",
        6,
        16,
        1,
        "A",
        "mdi:current-ac",
        slider=True,
        config=False,
    ),
)

NUMBER_BY_KEY = {spec.key: spec for spec in NUMBER_SPECS}

INT_KEYS = {
    "solar.base_current_a",
    "solar.boost_current_a",
    "night.current_a",
    "manual_current_a",
}

DEFAULT_MANUAL_CURRENT_A = 10

CONTROL_MODES = ("Automatico", "Manuale", "Spento")

DAY_NAMES_IT = {
    "mon": "lunedì",
    "tue": "martedì",
    "wed": "mercoledì",
    "thu": "giovedì",
    "fri": "venerdì",
    "sat": "sabato",
    "sun": "domenica",
}

# nome con l'articolo, per i testi delle entità: «Auto pronta il lunedì», «Auto pronta la domenica»
DAY_LABELS_IT = {
    day: (f"la {name}" if day == "sun" else f"il {name}") for day, name in DAY_NAMES_IT.items()
}
