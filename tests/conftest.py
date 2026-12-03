import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from ejecucion.cargar import cargar_prompts  # noqa: E402


@pytest.fixture(scope="session")
def raiz():
    return RAIZ


@pytest.fixture(scope="session")
def principal():
    return cargar_prompts(RAIZ / "data" / "prompts_main.csv")
