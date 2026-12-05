"""pytest configuration for the C4 diagram tooling tests (scripts/c4).

Puts scripts/c4 on sys.path so tests can `import generate_diagrams`, and
provides the fixture loader the generator tests use.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

C4_DIR = Path(__file__).resolve().parent.parent
if str(C4_DIR) not in sys.path:
    sys.path.insert(0, str(C4_DIR))

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def load_fixture():
    """Return a callable that loads a JSON fixture by basename (no extension)."""

    def _load(name: str) -> dict:
        path = FIXTURES_DIR / f"{name}.json"
        with path.open() as f:
            return json.load(f)

    return _load
