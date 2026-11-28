"""Driver dei modelli di wallbox.

Ogni modello ha un modulo con la propria classe, che implementa `WallboxDriver`.
Per aggiungere un modello: nuovo modulo, voce in `DRIVERS`, nient'altro nel core.
"""

from __future__ import annotations

from .base import CannotConnect, InvalidAuth, WallboxDriver, WallboxState
from .tuya import TuyaWallbox

DRIVERS: dict[str, type[WallboxDriver]] = {"tuya_cloud": TuyaWallbox}

__all__ = [
    "DRIVERS",
    "CannotConnect",
    "InvalidAuth",
    "TuyaWallbox",
    "WallboxDriver",
    "WallboxState",
]
