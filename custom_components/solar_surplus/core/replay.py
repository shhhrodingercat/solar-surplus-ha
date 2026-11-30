"""Replay della logica su una cronologia esportata da Home Assistant.

Il core è puro, quindi si può rieseguire il controllore su dati storici con
soglie diverse. La linea B (wallbox) è separata dalla linea A (casa e
microinverter): le misure storiche di produzione e contatore non dipendono da
ciò che fa l'auto, quindi la simulazione è fedele. L'unica cosa simulata è la
risposta della wallbox ai comandi (ritardi e potenza per ampere).
"""

from __future__ import annotations

import csv
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .config import Config
from .controller import Controller
from .estimator import estimate, legacy_estimate
from .models import CommandKind, Inputs, LogEntry

Series = dict[str, list[tuple[datetime, float]]]


@dataclass
class ReplayConfig:
    production_entity: str | None = "sensor.micro_inverter_power"
    meter_entity: str | None = "sensor.contatore_potenza"
    meter_scale: float = 1000.0
    """Fattore per portare il contatore in W (il sensore reale è in kW)."""
    export_entity: str | None = None
    import_entity: str | None = None
    power_scale: float = 1.0
    """Fattore per produzione, export e import (W = 1, kW = 1000)."""
    wallbox_entity: str | None = "sensor.wallbox_potenza"
    """Potenza reale della wallbox, se presente nei dati: serve per il confronto."""
    timezone: str = "Europe/Rome"
    tick_s: int = 60
    sunrise: str = "07:30"
    sunset: str = "16:55"
    connected: list[str] = field(default_factory=list)
    """Finestre 'HH:MM-HH:MM' in cui l'auto è collegata; vuoto = sempre collegata."""


@dataclass
class ReplayResult:
    rows: list[dict[str, Any]]
    actual_rows: list[dict[str, Any]]
    logs: list[LogEntry]
    kpis: dict[str, float]
    actual_kpis: dict[str, float] | None
    config: Config
    replay_config: ReplayConfig


# ---------------------------------------------------------------------------- dati


def load_history(paths: Iterable[str | Path]) -> Series:
    """Legge uno o più CSV (entity_id, state, last_changed) in serie ordinate."""
    series: Series = {}
    for path in paths:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                try:
                    value = float(row["state"])
                except (KeyError, ValueError):
                    continue
                ts = datetime.fromisoformat(row["last_changed"].replace("Z", "+00:00"))
                series.setdefault(row["entity_id"], []).append((ts, value))
    for points in series.values():
        points.sort(key=lambda item: item[0])
    return series


class _Lookup:
    def __init__(self, points: list[tuple[datetime, float]]) -> None:
        self.times = [p[0] for p in points]
        self.values = [p[1] for p in points]

    def at(self, ts: datetime) -> float | None:
        idx = bisect_right(self.times, ts) - 1
        return self.values[idx] if idx >= 0 else None


REQUIRED = {
    "net_abs": ("production_entity", "meter_entity"),
    "house_signed": ("meter_entity",),
    "grid_signed": ("meter_entity",),
    "load_gross": ("production_entity", "meter_entity"),
    "export_import": ("export_entity", "import_entity"),
}


def _parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")[:2]
    return time(int(hours), int(minutes))


def _in_windows(local: time, windows: list[str]) -> bool:
    if not windows:
        return True
    for window in windows:
        start, end = window.split("-")
        if _parse_hhmm(start) <= local <= _parse_hhmm(end):
            return True
    return False


# ---------------------------------------------------------------------------- simulazione


@dataclass
class _Wallbox:
    charging: bool = False
    setpoint_a: int = 6
    on_at: datetime | None = None
    off_at: datetime | None = None


def run_replay(series: Series, cfg: Config, rcfg: ReplayConfig | None = None) -> ReplayResult:
    rcfg = rcfg or ReplayConfig()
    profile = cfg.estimator.profile
    for attr in REQUIRED[profile]:
        name = getattr(rcfg, attr)
        if not name or name not in series:
            raise ValueError(f"Nei dati manca l'entità {name or attr} (profilo {profile})")

    def lookup(name: str | None) -> _Lookup | None:
        return _Lookup(series[name]) if name and name in series else None

    production = lookup(rcfg.production_entity)
    meter = lookup(rcfg.meter_entity)
    exp = lookup(rcfg.export_entity)
    imp = lookup(rcfg.import_entity)
    actual_w = lookup(rcfg.wallbox_entity)
    used = [x for x in (production, meter, exp, imp) if x is not None]

    start = max(x.times[0] for x in used)
    end = max(x.times[-1] for x in used)
    tz = ZoneInfo(rcfg.timezone)
    sunrise, sunset = _parse_hhmm(rcfg.sunrise), _parse_hhmm(rcfg.sunset)
    tick = timedelta(seconds=rcfg.tick_s)
    wb_cfg = cfg.wallbox
    start_latency = timedelta(
        seconds=wb_cfg.start_command_delay_s
        + (wb_cfg.reboot_delay_s if wb_cfg.reboot_before_start else 0)
    )
    stop_latency = timedelta(seconds=wb_cfg.stop_latency_s)

    ctrl = Controller(cfg)
    wb = _Wallbox(setpoint_a=wb_cfg.min_current_a)
    rows: list[dict[str, Any]] = []
    actual_rows: list[dict[str, Any]] = []
    logs: list[LogEntry] = []

    t = start
    while t <= end:
        local = t.astimezone(tz)
        p = (production.at(t) or 0.0) * rcfg.power_scale if production else 0.0
        r = (meter.at(t) or 0.0) * rcfg.meter_scale if meter else 0.0
        ge = (exp.at(t) or 0.0) * rcfg.power_scale if exp else 0.0
        gi = (imp.at(t) or 0.0) * rcfg.power_scale if imp else 0.0

        if wb.on_at is not None and t >= wb.on_at:
            wb.charging, wb.on_at = True, None
        if wb.off_at is not None and t >= wb.off_at:
            wb.charging, wb.off_at = False, None
        w = wb.setpoint_a * wb_cfg.watts_per_amp if wb.charging else 0.0

        inp = Inputs(
            now=t,
            production_w=p,
            meter_w=r,
            grid_export_w=ge,
            grid_import_w=gi,
            wallbox_w=w,
            wallbox_connected=_in_windows(local.time(), rcfg.connected),
            wallbox_charging=wb.charging,
            current_setpoint_a=wb.setpoint_a,
            sun_up=sunrise <= local.time() <= sunset,
        )
        decision = ctrl.evaluate(inp)
        logs.extend(decision.logs)
        for cmd in decision.commands:
            if cmd.kind is CommandKind.START:
                wb.setpoint_a = cmd.current_a or wb.setpoint_a
                wb.on_at, wb.off_at = t + start_latency, None
            elif cmd.kind is CommandKind.STOP:
                wb.on_at = None
                if wb.charging or wb.off_at is None:
                    wb.off_at = t + stop_latency
            elif cmd.kind is CommandKind.SET_CURRENT and cmd.current_a:
                wb.setpoint_a = cmd.current_a

        est = decision.estimate
        assert est is not None
        rows.append(
            {
                "time": local,
                "production_w": p,
                "meter_w": r,
                "grid_export_w": ge,
                "grid_import_w": gi,
                "house_load_w": est.house_load_w,
                "gross_surplus_w": est.gross_surplus_w,
                "sign": est.sign,
                "wallbox_w": w,
                "export_w": est.export_w,
                "import_w": est.import_w,
                "mode": decision.mode.value,
                "setpoint_a": wb.setpoint_a,
                "stop_timer": ctrl.stop_timer_active,
            }
        )

        if actual_w is not None:
            aw = actual_w.at(t) or 0.0
            a_est = estimate(p, r, aw, cfg.estimator, export_w=ge, import_w=gi)
            l_exp, l_imp = legacy_estimate(p, r, aw)
            actual_rows.append(
                {
                    "time": local,
                    "wallbox_w": aw,
                    "gross_surplus_w": a_est.gross_surplus_w,
                    "import_w": a_est.import_w,
                    "legacy_import_w": l_imp,
                    "legacy_export_w": l_exp,
                }
            )
        t += tick

    threshold = cfg.solar.stop_import_w
    return ReplayResult(
        rows=rows,
        actual_rows=actual_rows,
        logs=logs,
        kpis=_kpis(rows, rcfg.tick_s, threshold, logs),
        actual_kpis=_kpis(actual_rows, rcfg.tick_s, threshold, None) if actual_rows else None,
        config=cfg,
        replay_config=rcfg,
    )


# ---------------------------------------------------------------------------- indicatori


def _kpis(
    rows: list[dict[str, Any]], tick_s: int, threshold: float, logs: list[LogEntry] | None
) -> dict[str, float]:
    hours = tick_s / 3600
    active = [r for r in rows if r["wallbox_w"] > 0]
    energy = sum(r["wallbox_w"] for r in active) * hours / 1000
    solar = sum(min(r["wallbox_w"], r["gross_surplus_w"]) for r in active) * hours / 1000
    sessions, previous = 0, False
    for r in rows:
        on = r["wallbox_w"] > 0
        if on and not previous:
            sessions += 1
        previous = on
    kpis = {
        "sessions": float(sessions),
        "car_energy_kwh": energy,
        "car_solar_kwh": solar,
        "car_grid_kwh": energy - solar,
        "solar_share_pct": 100 * solar / energy if energy else 0.0,
        "minutes_charging": len(active) * tick_s / 60,
        "minutes_import_over": sum(1 for r in active if r["import_w"] > threshold) * tick_s / 60,
        "avg_import_w": (sum(r["import_w"] for r in active) / len(active)) if active else 0.0,
    }
    if "legacy_import_w" in (rows[0] if rows else {}):
        kpis["legacy_minutes_import_over"] = (
            sum(1 for r in active if r["legacy_import_w"] > threshold) * tick_s / 60
        )
        kpis["legacy_avg_import_w"] = (
            (sum(r["legacy_import_w"] for r in active) / len(active)) if active else 0.0
        )
    if logs is not None:
        kpis["starts"] = float(sum(1 for e in logs if e.code == "solar_started"))
        kpis["stops"] = float(
            sum(1 for e in logs if e.code in {"stop_timer", "sunset", "disconnected"})
        )
        kpis["current_changes"] = float(sum(1 for e in logs if e.code == "current_changed"))
    return kpis


def format_report(result: ReplayResult, *, timezone: str | None = None) -> str:
    """Testo riassuntivo: eventi della simulazione e confronto con lo storico reale."""
    tz = ZoneInfo(timezone or result.replay_config.timezone)
    lines: list[str] = ["EVENTI SIMULATI"]
    if not result.logs:
        lines.append("  (nessuno)")
    for entry in result.logs:
        stamp = entry.time.astimezone(tz).strftime("%d/%m %H:%M")
        lines.append(f"  {stamp}  {entry.message}")

    threshold = result.config.solar.stop_import_w

    def block(title: str, k: dict[str, float], simulated: bool) -> list[str]:
        out = [f"\n{title}"]
        out.append(
            f"  energia auto            {k['car_energy_kwh']:.2f} kWh "
            f"in {k['minutes_charging']:.0f} min"
        )
        out.append(
            f"  quota solare stimata    {k['solar_share_pct']:.0f}%  "
            f"({k['car_solar_kwh']:.2f} kWh solare, {k['car_grid_kwh']:.2f} kWh rete)"
        )
        out.append(f"  import medio in carica  {k['avg_import_w']:.0f} W")
        out.append(f"  minuti con import > {threshold:.0f} W  {k['minutes_import_over']:.0f}")
        out.append(f"  sessioni                {k['sessions']:.0f}")
        if simulated:
            out.append(
                f"  avvii {k['starts']:.0f}, stop {k['stops']:.0f}, "
                f"cambi di corrente {k['current_changes']:.0f}"
            )
        elif "legacy_minutes_import_over" in k:
            out.append(
                f"  vecchio prelievo_rete: medio {k['legacy_avg_import_w']:.0f} W, "
                f"minuti oltre soglia {k['legacy_minutes_import_over']:.0f}"
            )
        return out

    lines += block("SIMULAZIONE", result.kpis, True)
    if result.actual_kpis is not None:
        lines += block("STORICO REALE (potenza wallbox misurata)", result.actual_kpis, False)
    return "\n".join(lines)
