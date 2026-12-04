"""Shared paths and fixtures for the event-format tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

# The old site tree this toolkit was cut from (read-only source material). Tests that
# need it are skipped once it is gone.
OLD_TREE = REPO.parent


def _copy(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("docs", "private", "__pycache__"))
    return dst


@pytest.fixture(scope="session")
def repo() -> Path:
    return REPO


@pytest.fixture(scope="session")
def example_dir() -> Path:
    return REPO / "examples" / "iros2026"


@pytest.fixture(scope="session")
def starter() -> Path:
    return REPO / "starter"


@pytest.fixture(scope="session")
def reference_dir() -> Path:
    return REPO / "tests" / "reference" / "iros2026"


@pytest.fixture(scope="session")
def old_iros() -> Path:
    path = OLD_TREE / "examples" / "iros2026"
    if not (path / "event_config.json").is_file():
        pytest.skip("the old site tree is not next to the toolkit")
    return path


@pytest.fixture(scope="session")
def old_event() -> Path:
    path = OLD_TREE / "event"
    if not (path / "event_config.json").is_file():
        pytest.skip("the old site tree is not next to the toolkit")
    return path


@pytest.fixture
def copy_event(tmp_path):
    """copy_event(src, name) -> a copy of an event folder that the test may change."""
    def copy(src: Path, name: str = "event") -> Path:
        return _copy(src, tmp_path / name)
    return copy


@pytest.fixture
def example_copy(copy_event, example_dir) -> Path:
    return copy_event(example_dir, "iros2026")


@pytest.fixture
def starter_copy(copy_event, starter) -> Path:
    return copy_event(starter, "starter")
