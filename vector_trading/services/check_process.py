"""The look-ahead check's evaluations, each in a fresh process (Spec 06 section 3.5).

Every evaluation of the check (the full run, each prefix, each lookback window) starts a new
interpreter (``vector_trading.host.lookahead_child``): never a fork, never a reused worker. The
child gets only its own panel and the alphas to load, over its stdin; it sends back the weights as
JSON on its stdout. This module builds the request, starts and watches the child (cancel,
timeout, size limit), and checks what comes back. The comparison and the verdict stay in
``services/check.py``. A child that fails in any way raises: it never gives a weight.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
import types
from array import array
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast

from vector_trading import _core, errors, ta
from vector_trading.errors import (
    AlphaError,
    AlphaOutputError,
    CancelledError,
    ConfigError,
    InternalError,
)
from vector_trading.fence import ALPHA_MODULE
from vector_trading.host import lookahead_child, registry

#: The longest one evaluation may take, in seconds.
EVAL_TIMEOUT = 600.0
#: How often the parent looks at the child, the cancel token and the clock, in seconds.
POLL = 0.05
#: The result may be at most this many bytes per row of the panel, plus :data:`RESULT_SLACK`.
RESULT_BYTES_PER_ROW = 40
RESULT_SLACK = 1 << 20
#: Evaluations that may run at once.
PARALLEL = max(1, min(4, os.cpu_count() or 1))

#: Errors a child may name; any other name becomes ``AlphaError``.
RAISED = frozenset(
    {
        "AlphaError", "AlphaOutputError", "AlphaImportError", "AlphaNotFoundError",
        "ConfigError", "DataError", "DuplicateAlphaError", "BannedMethodError",
        "LookaheadBiasError", "InternalError",
    }
)  # fmt: skip

#: Environment variables a child keeps: the system's, ``LC_*`` and the ``VT_`` ones that place
#: the home and restrict a bot (:data:`APP_ENV`), so the alpha runs with the same home and the
#: same bot restrictions. Nothing else passes: no connector key or field (``VT_CONNECTORS_*``),
#: no token of another program, no ``PYTHONPATH``.
SYSTEM_ENV = frozenset(
    {
        "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP",
        "TMPDIR", "LANG", "LANGUAGE", "TZ",
    }
)  # fmt: skip
#: The ``VT_`` variables the app reads that a child keeps; none holds a secret. The app reads
#: others too (the server's hosts, origins and remote name, the scheduler and job limits, the
#: cancel file, ``VT_CONNECTORS`` and the ``VT_CONNECTORS_*`` key and fields): a child needs none.
APP_ENV = frozenset(
    {
        "VT_HOME", "VT_ALPHAS_DIR", "VT_DATA_DIR", "VT_DB_PATH", "VT_PROFILES_DIR", "VT_BOT_ID",
        "VT_BOT_ORIGIN", "VT_BOT_DIR", "VT_UNSAFE_IMPORTS", "VT_DEBUG",
    }
)  # fmt: skip

#: Column types a panel holds (``_core._panel_from_columns``).
_DATETIME, _TEXT, _FLOAT = "datetime", "text", "float"

_CHILD_CODE = (
    "import json, sys\n"
    "sys.path[:] = json.loads(sys.stdin.buffer.readline())\n"
    "from vector_trading.host.lookahead_child import main\n"
    "main()\n"
)


# ---- what the child gets --------------------------------------------------------------------


def child_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The environment of a child: :data:`SYSTEM_ENV`, ``LC_*`` and :data:`APP_ENV`."""
    source = os.environ if environ is None else environ
    return {
        key: value
        for key, value in source.items()
        if key in SYSTEM_ENV or key in APP_ENV or key.startswith("LC_")
    }


def child_command() -> list[str]:
    """How a child starts: the interpreter in isolated mode, or the frozen app's switch."""
    if getattr(sys, "frozen", False):
        return [sys.executable, lookahead_child.FROZEN_SWITCH]
    return [sys.executable, "-I", "-c", _CHILD_CODE]


def child_path() -> list[str]:
    """The parent's ``sys.path`` as absolute paths (``-I`` drops ``PYTHONPATH`` and the current
    directory); only directory names, never data."""
    return [os.path.abspath(entry) if entry else os.getcwd() for entry in sys.path]


def params_for_child(spec: Any, given: dict[str, Any]) -> dict[str, Any]:
    """``given`` as JSON values, refused unless the JSON round trip gives back the same value
    of the same type."""
    out: dict[str, Any] = {}
    for name, value in given.items():
        if type(value) not in (bool, int, float, str):
            raise ConfigError(
                f"parameter '{name}' of alpha '{spec.name}' is a {type(value).__name__}: the "
                "look-ahead check passes only plain numbers, text and true/false to the alpha."
            )
        back = json.loads(json.dumps(value))
        same = type(back) is type(value) and (
            back == value or (isinstance(value, float) and math.isnan(value) and math.isnan(back))
        )
        if not same:
            raise ConfigError(
                f"parameter '{name}' of alpha '{spec.name}' does not keep its value through JSON "
                f"({value!r})."
            )
        out[name] = value
    return out


def encode_panel(panel: Any) -> tuple[dict[str, Any], bytes]:
    """``(header, body)`` of ``panel``: every column exactly (``datetime`` as UTC nanoseconds,
    ``symbol`` as text, numbers as 8-byte floats with a validity mask, so null and NaN stay
    apart), the interval and the row count. A column of any other type is refused."""
    parts: list[bytes] = []
    offset = 0
    columns: list[dict[str, Any]] = []

    def add(data: bytes) -> tuple[int, int]:
        nonlocal offset
        parts.append(data)
        at = offset
        offset += len(data)
        return at, len(data)

    dtypes = panel.dtypes
    for name in panel.columns:
        dtype = dtypes[name]
        series = panel[name]
        if name == "datetime":
            ns = _core._datetime_ns(panel)
            if any(v is None for v in ns):
                raise ConfigError("the panel has a row without a datetime.")
            at, size = add(array("q", cast(list[int], ns)).tobytes())
            columns.append({"name": name, "kind": "int", "offset": at, "size": size})
        elif name == "symbol" and dtype == "String":
            data = json.dumps(series.to_list(), ensure_ascii=False).encode("utf-8")
            at, size = add(data)
            columns.append({"name": name, "kind": "text", "offset": at, "size": size})
        elif dtype == "Float64":
            values = series.to_list()
            mask = bytes(0 if v is None else 1 for v in values)
            at, size = add(array("d", [0.0 if v is None else v for v in values]).tobytes())
            valid = add(mask) if not all(mask) else None
            column = {"name": name, "kind": "float", "offset": at, "size": size, "valid": valid}
            columns.append(column)
        else:
            raise ConfigError(
                f"column '{name}' of the panel is {dtype}: the look-ahead check copies only "
                "datetime, symbol and Float64 columns to its evaluation process."
            )
    header = {"interval": panel.interval, "rows": len(panel), "columns": columns}
    return header, b"".join(parts)


# ---- the alphas the child loads -------------------------------------------------------------


class _NotReproducible(Exception):
    """A function a fresh process cannot load again."""


def _find_code(code: types.CodeType, qualname: str) -> types.CodeType | None:
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            if const.co_qualname == qualname:
                return const
            found = _find_code(const, qualname)
            if found is not None:
                return found
    return None


def _module_entry(fn: Any, modules: dict[str, dict[str, Any]]) -> tuple[str, str]:
    """``(module, qualname)`` of the plain-import function ``fn``, its module's text recorded in
    ``modules`` after checking that the text on disk compiles to ``fn``'s code."""
    if type(fn) is not types.FunctionType:
        raise _NotReproducible(f"it is a {type(fn).__name__}, not a function")
    module_name = fn.__module__
    qualname = fn.__qualname__
    if "<locals>" in qualname or "<lambda>" in qualname:
        raise _NotReproducible("it is defined inside a function")
    module = sys.modules.get(module_name or "")
    file = getattr(module, "__file__", None)
    if module is None or module_name == "__main__" or not file or not file.endswith(".py"):
        raise _NotReproducible(f"its module '{module_name}' is not an importable Python file")
    entry = modules.get(module_name)
    if entry is None:
        try:
            text = Path(file).read_text(encoding="utf-8")
            compiled = compile(text, file, "exec", dont_inherit=True)
        except (OSError, SyntaxError, ValueError) as exc:
            raise _NotReproducible(f"its module file cannot be read again: {exc}") from None
        entry = {"name": module_name, "file": file, "text": text, "code": compiled}
        modules[module_name] = entry
    found = _find_code(entry["code"], qualname)
    if found is None or found != fn.__code__:
        raise _NotReproducible(
            f"its module file {file} changed since it was imported (restart the program)"
        )
    return module_name, qualname


def _fix_hint(name: str, reason: str) -> str:
    return (
        f"alpha '{name}' cannot be loaded again in a fresh process: {reason}. Define it in a file "
        "of the alphas directory, or at the top level of an importable module."
    )


@dataclass
class Request:
    """What every child of one check gets besides its panel and parameters."""

    spec: Any
    header: dict[str, Any]


def build_request(spec: Any) -> Request:
    """The loads and the alpha a child needs, from the parent's registries; the parameters are
    given with each evaluation."""
    with registry._FRESH:
        alphas = dict(registry.ALPHAS)
        custom: dict[str, Any] = dict(vars(ta)["CUSTOM"])
        loaded = dict(registry.LOADED)
        made = dict(registry._MADE)
    modules: dict[str, dict[str, Any]] = {}
    needed: dict[str, tuple[str, str, bool]] = {}
    register: set[str] = set()
    plain: list[dict[str, Any]] = []
    missing_alphas: dict[str, str] = {}
    for name, other in alphas.items():
        if other._source is not None:
            digest = other.source_hash or registry.source_hash(other._source)
            needed[digest] = (other.file or "<editor>", other._source, other._unsafe)
            register.add(digest)
            continue
        if getattr(other, "_blend", None) is not None:
            continue
        try:
            module_name, qualname = _module_entry(other.fn, modules)
        except _NotReproducible as exc:
            missing_alphas[name] = _fix_hint(name, str(exc))
            continue
        plain.append(
            {
                "name": name, "module": module_name, "qualname": qualname,
                "hash": lookahead_child.code_hash(other.fn), "description": other.description,
                "data": other.data, "lookback": other.lookback, "tags": list(other.tags),
            }
        )  # fmt: skip
    operators: list[dict[str, Any]] = []
    missing_operators: dict[str, str] = {}
    for name, fn in custom.items():
        record = made.get(id(fn))
        if record is not None and record[0] is fn and record[1] in loaded:
            needed[record[1]] = loaded[record[1]]
            continue
        owner = str(getattr(fn, "__module__", None) or "")
        if owner.startswith(ALPHA_MODULE) and owner[len(ALPHA_MODULE) :] in loaded:
            # made by a loaded source (a callable object, say): that source registers it again
            needed[owner[len(ALPHA_MODULE) :]] = loaded[owner[len(ALPHA_MODULE) :]]
            continue
        try:
            module_name, qualname = _module_entry(fn, modules)
        except _NotReproducible as exc:
            missing_operators[name] = (
                f"the operator cannot be loaded again in a fresh process: {exc}. Define it in an "
                "alpha file or at the top level of an importable module."
            )
            continue
        operators.append(
            {"name": name, "module": module_name, "qualname": qualname,
             "hash": lookahead_child.code_hash(fn)}
        )  # fmt: skip
    target: dict[str, Any]
    blend = getattr(spec, "_blend", None)
    if spec._source is not None:
        digest = spec.source_hash or registry.source_hash(spec._source)
        needed.setdefault(digest, (spec.file or "<editor>", spec._source, spec._unsafe))
        target = {"kind": "source", "digest": digest, "name": spec.name}
    elif blend is not None:
        weights = dict(blend["weights"])
        target = {"kind": "blend", "weights": weights, "normalize": blend["normalize"]}
    else:
        if spec.name in missing_alphas or alphas.get(spec.name) is not spec:
            try:
                module_name, qualname = _module_entry(spec.fn, modules)
            except _NotReproducible as exc:
                raise ConfigError(_fix_hint(spec.name, str(exc))) from None
            plain.append(
                {
                    "name": spec.name, "module": module_name, "qualname": qualname,
                    "hash": lookahead_child.code_hash(spec.fn),
                    "description": spec.description, "data": spec.data,
                    "lookback": spec.lookback, "tags": list(spec.tags),
                }
            )  # fmt: skip
            missing_alphas.pop(spec.name, None)
        target = {"kind": "registered", "name": spec.name}
    order = [d for d in loaded if d in needed] + [d for d in needed if d not in loaded]
    sources: list[dict[str, Any]] = []
    for digest in order:
        file, text, unsafe = needed[digest]
        if target.get("digest") == digest:
            target = {"kind": "source", "index": len(sources), "name": spec.name}
        sources.append(
            {"file": file, "text": text, "unsafe": unsafe, "register": digest in register}
        )
    by_import = list(sys.modules)
    ordered_modules = sorted(
        modules.values(),
        key=lambda m: by_import.index(m["name"]) if m["name"] in by_import else len(by_import),
    )
    header = {
        "modules": [{k: m[k] for k in ("name", "file", "text")} for m in ordered_modules],
        "sources": sources,
        "alphas": plain,
        "operators": operators,
        "missing_alphas": missing_alphas,
        "missing_operators": missing_operators,
        "target": target,
    }
    return Request(spec, header)


# ---- one child ------------------------------------------------------------------------------


def _start(command: list[str]) -> subprocess.Popen[bytes]:
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    try:
        return subprocess.Popen(  # noqa: S603 - our own interpreter, fixed arguments
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            env=child_env(),
            close_fds=True,
            **options,
        )
    except OSError as exc:
        raise InternalError(
            f"the look-ahead check could not start its evaluation process: {exc}."
        ) from exc


def _kill(child: subprocess.Popen[bytes]) -> None:
    """Stop the child and every process of its group (POSIX), then reap it."""
    if child.poll() is None:
        if sys.platform == "win32":
            child.kill()
        else:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                child.kill()
    elif sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(child.pid, signal.SIGKILL)  # a grandchild may outlive the child
    child.wait()


def _reader(stream: IO[bytes], limit: int, out: list[bytes], over: list[bool]) -> None:
    total = 0
    while True:
        chunk = stream.read(1 << 16)
        if not chunk:
            return
        total += len(chunk)
        if total > limit:
            over.append(True)
            return
        out.append(chunk)


def _writer(stream: IO[bytes], data: bytes, failed: list[BaseException]) -> None:
    try:
        stream.write(data)
        stream.flush()
    except (BrokenPipeError, OSError, ValueError) as exc:  # the child ended early
        failed.append(exc)


def _raised(error: Any) -> Exception:
    """The exception a child reported, of an allowed class only."""
    bad: Exception = AlphaError(
        "the look-ahead check's evaluation process returned no valid result."
    )
    if not isinstance(error, dict):
        return bad
    kind = error.get("type")
    message = error.get("message")
    trace = error.get("traceback")
    text = message if isinstance(message, str) else "the alpha failed"
    cls: type[Exception] = AlphaError
    if isinstance(kind, str) and kind in RAISED:
        cls = getattr(errors, kind)
    exc: Exception = cls(text[: lookahead_child.TEXT_LIMIT])
    if isinstance(trace, str):
        exc.details = {"traceback": trace[-lookahead_child.TEXT_LIMIT :]}  # type: ignore[attr-defined]
    return exc


def parse_result(raw: bytes, rows: int) -> tuple[str, list[Any], float]:
    """``(dtype, weights, seconds)`` of a child's output, or the exception it names. Raises
    ``AlphaError`` for output that is not exactly one valid result and ``AlphaOutputError`` for
    weights of the wrong length or type. Nothing of the output is run."""
    bad = AlphaError("the look-ahead check's evaluation process returned no valid result.")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise bad from None
    if not isinstance(value, dict):
        raise bad
    if set(value) == {"error"}:
        raise _raised(value["error"])
    if set(value) != {"dtype", "weights", "seconds"}:
        raise bad
    dtype, weights, seconds = value["dtype"], value["weights"], value["seconds"]
    if dtype not in ("Float64", "Int64") or not isinstance(weights, list):
        raise AlphaOutputError(f"the alpha returned weights of type {dtype!r}, not numbers.")
    if len(weights) != rows:
        raise AlphaOutputError(
            f"the alpha returned {len(weights)} rows, but df has {rows}. Return a Series built "
            "from df, with the same rows in the same order."
        )
    kinds: tuple[type, ...] = (float,) if dtype == "Float64" else (int,)
    for item in weights:
        if item is not None and (type(item) not in kinds):
            raise AlphaOutputError(
                f"the alpha's {dtype} weights hold {type(item).__name__} {item!r}."
            )
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
        raise bad
    return dtype, weights, float(seconds)


def evaluate_in_child(
    request: Request,
    panel: Any,
    given: dict[str, Any],
    cancel: Any = None,
    timeout: float | None = None,
) -> tuple[str, list[Any], float]:
    """``(dtype, weights, seconds)`` of the alpha of ``request`` on ``panel`` with the
    parameters ``given``, evaluated by a new process. Raises on every failure of the child (see
    :func:`parse_result`), ``CancelledError`` when ``cancel`` is cancelled, ``AlphaError`` on a
    timeout."""
    params = params_for_child(request.spec, given)
    panel_header, body = encode_panel(panel)
    header = {**request.header, "params": params, "panel": panel_header}
    data = (
        json.dumps(child_path()).encode("utf-8")
        + b"\n"
        + lookahead_child.frame(json.dumps(header).encode("utf-8"))
        + lookahead_child.frame(body)
    )
    limit = RESULT_SLACK + RESULT_BYTES_PER_ROW * panel_header["rows"]
    deadline = time.monotonic() + (EVAL_TIMEOUT if timeout is None else timeout)
    child = _start(child_command())
    out: list[bytes] = []
    over: list[bool] = []
    failed: list[BaseException] = []
    stdin, stdout = cast(IO[bytes], child.stdin), cast(IO[bytes], child.stdout)  # both PIPE
    reader = threading.Thread(target=_reader, args=(stdout, limit, out, over), daemon=True)
    writer = threading.Thread(target=_writer, args=(stdin, data, failed), daemon=True)
    reader.start()
    writer.start()
    try:
        while child.poll() is None:
            if over:
                raise AlphaError(
                    "the look-ahead check's evaluation process returned more output than the "
                    "panel's weights can take."
                )
            if cancel is not None and cancel.cancelled:
                raise CancelledError("cancelled")
            if time.monotonic() > deadline:
                raise AlphaError(
                    f"one evaluation of the alpha took more than {EVAL_TIMEOUT:g} s in the "
                    "look-ahead check."
                )
            reader.join(POLL)
        reader.join(5.0)
    finally:
        _kill(child)
        for stream in (stdin, stdout):
            with contextlib.suppress(OSError):
                stream.close()
    code = child.returncode
    if code != lookahead_child.EXIT_OK:
        how = f"signal {-code}" if code < 0 else f"exit code {code}"
        raise AlphaError(f"the look-ahead check's evaluation process ended with {how}.")
    if over or reader.is_alive():
        raise AlphaError(
            "the look-ahead check's evaluation process returned more output than the panel's "
            "weights can take."
        )
    return parse_result(b"".join(out), panel_header["rows"])


def evaluate_many(
    request: Request, panels: list[Any], given: dict[str, Any], cancel: Any = None
) -> Generator[tuple[str, list[Any], float], None, None]:
    """The results of :func:`evaluate_in_child` for ``panels``, in their order, with up to
    :data:`PARALLEL` children at once. The first failure is raised once the earlier panels'
    results were given."""
    from concurrent.futures import ThreadPoolExecutor

    if len(panels) <= 1 or PARALLEL <= 1:
        for panel in panels:
            yield evaluate_in_child(request, panel, given, cancel)
        return
    stop = _Stop(cancel)
    with ThreadPoolExecutor(max_workers=PARALLEL, thread_name_prefix="vt-lookahead") as pool:
        futures = [pool.submit(evaluate_in_child, request, p, given, stop) for p in panels]
        try:
            for future in futures:
                yield future.result()
        finally:
            stop.cancel()
            for future in futures:
                future.cancel()


class _Stop:
    """A cancel token that is cancelled by its own :meth:`cancel` or by ``outer``."""

    def __init__(self, outer: Any) -> None:
        self.outer = outer
        self.own = False

    def cancel(self) -> None:
        self.own = True

    @property
    def cancelled(self) -> bool:
        return self.own or bool(self.outer is not None and self.outer.cancelled)
