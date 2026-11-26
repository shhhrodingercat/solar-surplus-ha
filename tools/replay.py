#!/usr/bin/env python3
"""Replay della logica di ricarica sui CSV esportati dalla cronologia di Home Assistant.

Esempi:
    python tools/replay.py data/giorno1.csv data/giorno2.csv
    python tools/replay.py data/*.csv --config examples/config.replay.yaml
    python tools/replay.py data/*.csv --set solar.start_export_w=500
    python tools/replay.py data/*.csv --sweep solar.start_export_w=200,300,500,800
    python tools/replay.py data/giorno1.csv --timeline out/timeline.csv
"""

from __future__ import annotations

import argparse
import copy
import csv
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _loadcore import load_core  # noqa: E402

core = load_core()

REPLAY_KEYS = {
    "production_entity",
    "meter_entity",
    "meter_scale",
    "wallbox_entity",
    "timezone",
    "tick_s",
    "sunrise",
    "sunset",
    "connected",
}


def parse_value(text: str) -> Any:
    lowered = text.strip().lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"none", "null", ""}:
        return None
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            continue
    return text


def set_path(data: dict[str, Any], dotted: str, value: Any) -> None:
    node = data
    *parents, leaf = dotted.split(".")
    for key in parents:
        node = node.setdefault(key, {})
    node[leaf] = value


def build(raw: dict[str, Any]):
    raw = copy.deepcopy(raw)
    replay_raw = raw.pop("replay", {}) or {}
    unknown = set(replay_raw) - REPLAY_KEYS
    if unknown:
        raise SystemExit(f"Parametri replay sconosciuti: {', '.join(sorted(unknown))}")
    return core.load_config(raw), core.ReplayConfig(**replay_raw)


def load_raw(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    import yaml  # PyYAML serve solo per leggere il file di configurazione

    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def run_files(files: list[str], raw: dict[str, Any]):
    cfg, rcfg = build(raw)
    results = []
    for path in files:
        results.append((path, core.run_replay(core.load_history([path]), cfg, rcfg)))
    return results


def total(results) -> dict[str, float]:
    keys = (
        "car_energy_kwh",
        "car_solar_kwh",
        "minutes_import_over",
        "minutes_charging",
        "sessions",
        "starts",
        "stops",
        "current_changes",
    )
    out = {k: sum(r.kpis.get(k, 0.0) for _, r in results) for k in keys}
    out["solar_share_pct"] = (
        100 * out["car_solar_kwh"] / out["car_energy_kwh"] if out["car_energy_kwh"] else 0.0
    )
    return out


def write_timeline(path: Path, result) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(result.rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in result.rows:
            writer.writerow({**row, "time": row["time"].isoformat()})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("files", nargs="+", help="CSV con colonne entity_id, state, last_changed")
    ap.add_argument("--config", help="file YAML con le sezioni replay, solar, wallbox, ...")
    ap.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="CHIAVE=VALORE",
        help="sovrascrive un parametro, per esempio solar.start_export_w=500",
    )
    ap.add_argument(
        "--sweep",
        metavar="CHIAVE=V1,V2,...",
        help="ripete il replay con valori diversi di un parametro e confronta",
    )
    ap.add_argument(
        "--timeline",
        metavar="FILE.csv",
        help="scrive la timeline minuto per minuto (solo con un CSV)",
    )
    args = ap.parse_args()

    raw = load_raw(args.config)
    for item in args.set:
        key, _, value = item.partition("=")
        set_path(raw, key, parse_value(value))

    if args.sweep:
        key, _, values = args.sweep.partition("=")
        print(
            f"{'valore':>10} {'kWh auto':>9} {'solare %':>9} {'min import>':>12} "
            f"{'sessioni':>9} {'avvii':>6} {'stop':>5}"
        )
        for value in values.split(","):
            trial = copy.deepcopy(raw)
            set_path(trial, key, parse_value(value))
            t = total(run_files(args.files, trial))
            print(
                f"{value:>10} {t['car_energy_kwh']:>9.2f} {t['solar_share_pct']:>9.0f} "
                f"{t['minutes_import_over']:>12.0f} {t['sessions']:>9.0f} "
                f"{t['starts']:>6.0f} {t['stops']:>5.0f}"
            )
        return

    results = run_files(args.files, raw)
    for path, result in results:
        print(f"=== {path}")
        print(core.format_report(result))
        print()
    if len(results) > 1:
        t = total(results)
        print(
            f"=== TOTALE ({len(results)} file): {t['car_energy_kwh']:.2f} kWh, "
            f"{t['solar_share_pct']:.0f}% solare, {t['sessions']:.0f} sessioni"
        )
    if args.timeline:
        if len(results) != 1:
            raise SystemExit("--timeline richiede un solo CSV")
        write_timeline(Path(args.timeline), results[0][1])
        print(f"Timeline scritta in {args.timeline}")


if __name__ == "__main__":
    main()
