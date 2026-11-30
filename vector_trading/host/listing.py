"""The alpha listing of ``GET /api/v1/alphas``: :func:`rediscover` loads the alpha files as
``registry.discover_alphas`` does, and reuses a settled listing while nothing a load reads has
changed (issue #481)."""

from __future__ import annotations

import builtins
import io
import math
import sys
import threading
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vector_trading import ta
from vector_trading.host import import_check, registry, surface


@dataclass
class _Listing:
    """One directory's last full discovery by :func:`rediscover`."""

    files: tuple[tuple[str, bytes], ...]  # (file name, exact bytes), sorted by name
    inputs: tuple[Any, ...]  # :func:`_load_inputs` after the run
    count: int  # the count of ``registry._RAN`` after the run, or after the last reuse
    result: tuple[Any, ...]  # :func:`_listing_result` of the run
    errors: dict[str, str]
    settled: bool  # the run before gave the same result from the same inputs


_LISTINGS: dict[str, _Listing] = {}
_LISTING_LOCK = threading.Lock()


def _alpha_files(directory: Path) -> list[Path]:
    """The files ``registry.discover_alphas`` loads, in its order."""
    return [p for p in sorted(directory.glob("*.py")) if not p.name.startswith("_")]


def _read_all(paths: list[Path]) -> tuple[tuple[str, bytes], ...] | None:
    """``(name, bytes)`` of each file; None when one cannot be read."""
    try:
        return tuple((p.name, p.read_bytes()) for p in paths)
    except OSError:
        return None


def _identities(namespace: dict[str, Any]) -> tuple[tuple[str, int], ...]:
    return tuple((name, id(value)) for name, value in namespace.items())


def _load_inputs() -> tuple[Any, ...]:
    """Everything besides the file bytes that a checked load reads or a listing shows, by
    identity: the import check (its function here, its rules and the alpha surface), the module
    objects it resolves names against and the builtins alpha code runs with, ``ta`` with its
    custom operators and ``__all__``, the registered alphas and the load records. A value
    rebound anywhere in them changes this tuple. When the check comes to read another value
    (run-time configuration, say), that value belongs here."""
    package = sys.modules["vector_trading"]
    return (
        id(registry.check_imports),
        _identities(vars(import_check)),
        _identities(vars(surface)),
        _identities(vars(package)),
        _identities(vars(ta)),
        _identities(registry._custom()),
        tuple(ta.__all__),
        _identities(vars(math)),
        _identities(vars(typing)),
        _identities(vars(builtins)),
        _identities(registry.ALPHAS),
        tuple(registry.LOADED),
        bool(registry._STALE),
    )


def _listing_result(errors: dict[str, str]) -> tuple[Any, ...]:
    """What a listing shows after a discovery, by value: the errors, the registered alphas and
    ``ta.__all__``."""
    alphas = tuple(
        (name, spec.file, repr(spec.to_dict())) for name, spec in registry.ALPHAS.items()
    )
    return (tuple(errors.items()), alphas, tuple(ta.__all__))


def _decoded(data: bytes) -> str:
    """``data`` as :meth:`Path.read_text` decodes a file holding it (universal newlines)."""
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()


def rediscover(directory: Path | str) -> dict[str, str]:
    """``registry.discover_alphas`` with the import check on, for the alpha listing; the same
    result, but a settled listing is reused instead of loading the files again.

    A full discovery is kept when no other alpha code ran while it did (``registry._RAN``) and
    no custom operator is registered: an operator outlives its load and later loads may call it
    and see what earlier ones left in it. It settles when the discovery before it read the same
    bytes, nothing changed in between (:func:`_load_inputs`, ``registry._RAN``) and both gave
    the same :func:`_listing_result`. A settled listing is reused while the files hold the same
    bytes, :func:`_load_inputs` is unchanged and no alpha code ran. Every byte that is reused
    was checked with the same rules, check and module objects, so checking it again could only
    give the same answer. Called from alpha code, it is ``registry.discover_alphas`` and keeps
    nothing."""
    if registry._alpha_on_stack():
        return registry.discover_alphas(directory)
    folder = Path(directory)
    key = str(folder.resolve())
    with _LISTING_LOCK:
        paths = _alpha_files(folder)
        files = _read_all(paths)
        last = _LISTINGS.pop(key, None)
        start = registry._alpha_code_ran()
        inputs = _load_inputs()
        same = (
            last is not None
            and files is not None
            and last.files == files
            and last.count + 1 == start
            and last.inputs == inputs
        )
        if same and last is not None and last.settled:
            last.count = start
            _LISTINGS[key] = last
            return dict(last.errors)
        errors: dict[str, str] = {}
        token = registry._LISTING_LOAD.set(True)
        try:
            if files is None:
                errors = registry.discover_alphas(folder)
            else:
                for path, (_, data) in zip(paths, files, strict=True):
                    try:
                        registry._register(path, _decoded(data), False)
                    except Exception as exc:
                        errors[path.name] = str(exc)
        finally:
            registry._LISTING_LOAD.reset(token)
        end = registry._alpha_code_ran()
        if files is None or end != start + 1 or registry._custom():
            return errors
        result = _listing_result(errors)
        settled = same and last is not None and last.result == result
        _LISTINGS[key] = _Listing(files, _load_inputs(), end, result, dict(errors), settled)
        return errors


def forget() -> None:
    """Forget every kept listing (``registry.clear``)."""
    _LISTINGS.clear()
