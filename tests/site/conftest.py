"""Shared fixtures of the site builder tests.

The bundled events are only ever built into temporary folders, and changed only in
memory (or in a copy made with `new_event`), so the toolkit stays untouched.
"""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

from event_tools.event.load import load_event
from event_tools.site.build import build

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "iros2026"
STARTER = REPO / "starter"


def _load_compare():
    """tests/reference/compare.py, imported by path (it is not a package)."""
    path = REPO / "tests" / "reference" / "compare.py"
    spec = importlib.util.spec_from_file_location("reference_compare", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def reference_compare():
    return _load_compare()


@pytest.fixture(scope="session")
def built_example(tmp_path_factory):
    """(output folder, report) of the IROS example built once into a temporary folder."""
    out = tmp_path_factory.mktemp("iros2026") / "docs"
    return out, build(EXAMPLE, out)


@pytest.fixture(scope="session")
def built_starter(tmp_path_factory):
    out = tmp_path_factory.mktemp("starter") / "docs"
    return out, build(STARTER, out)


def _set_setting(settings: dict, key: str, value) -> None:
    parts = key.split(".")
    for part in parts[:-1]:
        settings = settings[part]
    settings[parts[-1]] = value


@pytest.fixture(scope="session")
def set_setting():
    """set_setting(settings, "registration.status", "open") sets a dotted key."""
    return _set_setting


@pytest.fixture
def example_event():
    """A fresh in-memory copy of the example; change its settings freely."""
    event = load_event(EXAMPLE)
    event.settings = copy.deepcopy(event.settings)
    return event


@pytest.fixture
def starter_event():
    event = load_event(STARTER)
    event.settings = copy.deepcopy(event.settings)
    return event


@pytest.fixture(scope="session")
def example_dir() -> Path:
    return EXAMPLE


@pytest.fixture(scope="session")
def starter_dir() -> Path:
    return STARTER
