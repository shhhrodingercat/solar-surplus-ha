"""Interfaccia comune dei driver di wallbox."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


class CannotConnect(Exception):
    """Il dispositivo o il suo servizio non risponde."""


class InvalidAuth(Exception):
    """Credenziali rifiutate."""


@dataclass(frozen=True)
class WallboxState:
    work_state: int
    debug: str
    connected: bool
    charging: bool
    setpoint_a: int
    do_charge: bool
    power_w: float
    voltage_v: float
    current_a: float
    reported_at: datetime | None = None
    """Ultimo dato mandato dalla wallbox al cloud (lo shadow resta leggibile anche offline)."""


class WallboxDriver(ABC):
    """Contratto minimo: lettura dello stato e comandi di avvio, stop, corrente."""

    @abstractmethod
    async def async_read(self) -> WallboxState: ...

    @abstractmethod
    async def async_set_current(self, amps: int) -> None: ...

    @abstractmethod
    async def async_start(self, amps: int) -> None:
        """Avvia la ricarica (può richiedere minuti: reboot, attese)."""

    @abstractmethod
    async def async_stop(self) -> str | None:
        """Ferma la ricarica. Restituisce una nota se è servito un ripiego (es. riavvio)."""

    @abstractmethod
    async def async_reboot(self) -> None: ...

    async def async_shutdown(self) -> None:  # noqa: B027
        """Annulla le operazioni in corso."""

    @property
    def start_latency_s(self) -> float:
        """Tempo stimato tra il comando di avvio e l'inizio della ricarica."""
        return 0.0
