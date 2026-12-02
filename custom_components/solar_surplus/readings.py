"""Lettura delle sorgenti di potenza e riepilogo leggibile per il config flow."""

from __future__ import annotations

from typing import Any

from .core import EstimatorConfig, estimate
from .yaml_config import REQUIRED_SOURCES, PowerSource, Sources

UNAVAILABLE = ("unknown", "unavailable")


def read_power_w(hass: Any, source: PowerSource) -> float | None:
    """Legge un sensore di potenza e lo porta in W (usa l'unità o il fattore indicato)."""
    state = hass.states.get(source.entity_id)
    if state is None or state.state in UNAVAILABLE:
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    if source.scale is not None:
        return value * source.scale
    unit = state.attributes.get("unit_of_measurement")
    if unit == "kW":
        return value * 1000
    if unit == "MW":
        return value * 1_000_000
    return value


TEXTS = {
    "it": {
        "production": "Produzione fotovoltaica",
        "meter_net_abs": "Contatore sulla linea di casa (valore assoluto)",
        "meter_house_signed": "Contatore con segno sulla linea di casa",
        "meter_grid_signed": "Contatore con segno all'allaccio alla rete",
        "meter_load_gross": "Consumo totale della casa",
        "export": "Potenza immessa in rete (export)",
        "import": "Potenza prelevata dalla rete (import)",
        "unavailable": "non disponibile",
        "missing": (
            "Non riesco a leggere tutti i sensori scelti: controlla che esistano e che non siano "
            "«non disponibili», poi torna indietro."
        ),
        "exporting": "In questo momento stai **immettendo circa {w:.0f} W in rete**.",
        "importing": "In questo momento stai **prelevando circa {w:.0f} W dalla rete**.",
        "idle": "In questo momento lo scambio con la rete è **praticamente nullo**.",
        "load": " La casa consuma circa {w:.0f} W.",
        "net_abs_note": " (con questo schema il segno è una stima)",
        "signed_note": (
            "\n\nSe la frase non corrisponde a ciò che vedi sull'impianto, torna indietro e "
            "inverti la convenzione dei segni."
        ),
        "pair_note": (
            "\n\nSe la frase non corrisponde a ciò che vedi sull'impianto, torna indietro: "
            "probabilmente export e import sono scambiati."
        ),
        "car_note": "\n\nSe l'auto sta caricando, questi valori comprendono anche la sua potenza.",
    },
    "en": {
        "production": "PV production",
        "meter_net_abs": "House-line meter (absolute value)",
        "meter_house_signed": "Signed meter on the house line",
        "meter_grid_signed": "Signed meter at the grid connection",
        "meter_load_gross": "Total house consumption",
        "export": "Power fed into the grid (export)",
        "import": "Power drawn from the grid (import)",
        "unavailable": "unavailable",
        "missing": (
            "I cannot read all the chosen sensors: check they exist and are not "
            "'unavailable', then go back."
        ),
        "exporting": "Right now you are **feeding about {w:.0f} W into the grid**.",
        "importing": "Right now you are **drawing about {w:.0f} W from the grid**.",
        "idle": "Right now the exchange with the grid is **practically zero**.",
        "load": " The house consumes about {w:.0f} W.",
        "net_abs_note": " (with this scheme the sign is an estimate)",
        "signed_note": (
            "\n\nIf the sentence does not match what you see on your installation, go back and "
            "flip the sign convention."
        ),
        "pair_note": (
            "\n\nIf the sentence does not match what you see on your installation, go back: "
            "export and import may be swapped."
        ),
        "car_note": "\n\nIf the car is charging, these values also include its power.",
    },
}


def describe_readings(hass: Any, sources: Sources, language: str) -> dict[str, str]:
    """Testi per il passo «controlla le letture»: cosa leggo e cosa significa."""
    t = TEXTS["it" if language.startswith("it") else "en"]
    profile = sources.profile
    chosen = {
        "production": sources.production,
        "meter": sources.meter,
        "export": sources.grid_export,
        "import": sources.grid_import,
    }
    labels = {
        "production": t["production"],
        "meter": t[f"meter_{profile}"] if profile != "export_import" else "",
        "export": t["export"],
        "import": t["import"],
    }
    values: dict[str, float | None] = {}
    lines: list[str] = []
    for key in ("production", "meter", "export", "import"):
        source = chosen[key]
        if source is None:
            continue
        values[key] = read_power_w(hass, source)
        shown = f"**{values[key]:.0f} W**" if values[key] is not None else f"**{t['unavailable']}**"
        lines.append(f"- {labels[key]}: {shown} (`{source.entity_id}`)")

    required = REQUIRED_SOURCES[profile]
    if any(values.get(key) is None for key in required):
        return {"readings": "\n".join(lines), "result": t["missing"]}

    cfg = EstimatorConfig(
        profile=profile,
        invert_sign=sources.invert_sign,
        consumption_includes_wallbox=sources.consumption_includes_wallbox,
    )
    est = estimate(
        values.get("production") or 0.0,
        values.get("meter") or 0.0,
        0.0,
        cfg,
        export_w=values.get("export") or 0.0,
        import_w=values.get("import") or 0.0,
    )
    if est.export_w > 0:
        result = t["exporting"].format(w=est.export_w)
    elif est.import_w > 0:
        result = t["importing"].format(w=est.import_w)
    else:
        result = t["idle"]
    if values.get("production") is not None and est.house_load_w > 0:
        result += t["load"].format(w=est.house_load_w)
    if profile == "net_abs":
        result += t["net_abs_note"]
    if profile in ("house_signed", "grid_signed"):
        result += t["signed_note"]
    if profile == "export_import":
        result += t["pair_note"]
    if profile in ("grid_signed", "export_import"):
        result += t["car_note"]
    return {"readings": "\n".join(lines), "result": result}
