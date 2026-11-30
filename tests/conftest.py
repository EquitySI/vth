"""Fixtures for every test (Spec 26 section 4.7, Spec 20 section 6).

Every ``TestClient`` calls a loopback base URL, and the ``golden`` fixture compares a value with a
file under ``tests/golden/`` or, on request, rewrites that file.
"""

from __future__ import annotations

import json
import os
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

GOLDEN_ROOT = Path(__file__).resolve().parent / "golden"


class GoldenRewrittenWarning(UserWarning):
    """A golden file was rewritten because ``--update-golden`` or ``UPDATE_GOLDEN=1`` asked."""


def pytest_configure(config: pytest.Config) -> None:
    # Registered here, not in pyproject.toml, so a run that overrides the markers option keeps it.
    config.addinivalue_line(
        "markers",
        "serial: compares wall times on the whole machine; make check runs it after the workers",
    )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        default=False,
        help="rewrite the golden files under tests/golden/ whose content differs (UPDATE_GOLDEN=1)",
    )


def update_requested(flag: bool, environ: Mapping[str, str]) -> bool:
    """The rewrite runs only with ``--update-golden`` or with ``UPDATE_GOLDEN`` exactly ``1``."""
    return flag or environ.get("UPDATE_GOLDEN") == "1"


def golden_text(value: Any) -> str:
    """The text a rewrite writes: sorted keys, two-space indent and a final newline."""
    return json.dumps(value, indent=2, sort_keys=True) + "\n"


class Golden:
    """Compares a value with a golden file under ``root``, or rewrites the file on request."""

    def __init__(self, root: Path, update: bool) -> None:
        self.root = root
        self.update = update

    def check_json(self, name: str, actual: Any) -> None:
        """Pass when ``actual`` equals the JSON in ``root / name``.

        Without the update request a different or missing file fails and nothing is written. With
        it, a different or missing file is rewritten and a ``GoldenRewrittenWarning`` names it; an
        equal file is left byte for byte.
        """
        path = self.root / name
        exists = path.exists()
        expected = json.loads(path.read_text(encoding="utf-8")) if exists else None
        if exists and expected == actual:
            return
        if self.update:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(golden_text(actual), encoding="utf-8")
            warnings.warn(f"rewrote golden file {name}", GoldenRewrittenWarning, stacklevel=2)
            return
        hint = "rerun with --update-golden only if the change is intended (tests/golden/README.md)"
        if not exists:
            pytest.fail(f"golden file {name} does not exist; {hint}")
        assert actual == expected, f"golden file {name} differs; {hint}"


@pytest.fixture
def golden_root() -> Path:
    """The directory that ``golden`` names its files from; a test may override it."""
    return GOLDEN_ROOT


@pytest.fixture
def golden(request: pytest.FixtureRequest, golden_root: Path) -> Golden:
    flag = bool(request.config.getoption("--update-golden"))
    return Golden(golden_root, update_requested(flag, os.environ))


@pytest.fixture(autouse=True)
def loopback_test_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every ``TestClient`` calls ``http://127.0.0.1`` unless the test gives a ``base_url``.

    A loopback IP literal passes the Host rule and, without Fetch Metadata, the read rule, as
    curl on loopback does. The two list variables start empty; monkeypatch restores them, and
    whatever ``serve`` wrote, after the test.
    """
    original = TestClient.__init__

    def init(self: TestClient, *args: Any, **kwargs: Any) -> None:
        if len(args) < 2:
            kwargs.setdefault("base_url", "http://127.0.0.1")
        original(self, *args, **kwargs)

    monkeypatch.setattr(TestClient, "__init__", init)
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "")
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "")
