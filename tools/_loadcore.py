"""Carica il core come pacchetto autonomo `solar_core`, senza importare Home Assistant.

Il pacchetto dell'integrazione importerà Home Assistant: gli strumenti da riga di
comando e i test caricano quindi la cartella `core` direttamente dal percorso.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

CORE_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "solar_surplus" / "core"


def load_core() -> ModuleType:
    if "solar_core" in sys.modules:
        return sys.modules["solar_core"]
    spec = importlib.util.spec_from_file_location(
        "solar_core", CORE_DIR / "__init__.py", submodule_search_locations=[str(CORE_DIR)]
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["solar_core"] = module
    spec.loader.exec_module(module)
    return module
