import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from _loadcore import load_core  # noqa: E402

load_core()  # registra il pacchetto `solar_core`

ROME = ZoneInfo("Europe/Rome")


@pytest.fixture
def t0():
    return datetime(2026, 11, 23, 11, 0, tzinfo=ROME)
