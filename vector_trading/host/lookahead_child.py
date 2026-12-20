"""One evaluation of the look-ahead check in a fresh process (Spec 06 section 3.5).

The parent (``services/check_process.py``) starts this module in a new interpreter for every
evaluation of the check. It reads one request from stdin, loads the parent's alphas again from
what the request carries (the source texts the parent loaded, the plain-import modules' texts the
parent verified, a blend recipe), evaluates the alpha once on the panel it was sent, writes one
JSON object to the result stream and exits. It keeps reading stdin afterwards: the end of stdin
means the parent is gone, and the process exits at once.

Request (stdin): one line, the JSON list of ``sys.path`` entries; then an 8-byte big-endian length
and that many bytes of JSON header; then an 8-byte length and that many bytes of panel
(``_core._panel_to_bytes``, which also carries the trading day offset of the run's profile).
The header's ``limits`` are the CPU time and data the parent may give (``host/child_limits.py``);
the child lowers its own limits to them before any alpha code loads.
Result: ``{"dtype", "weights", "seconds"}`` or ``{"error": {"type", "message", "traceback"}}``.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import IO, Any

#: The command-line switch of a frozen build (the desktop sidecar) that runs this module.
FROZEN_SWITCH = "--vt-lookahead-child"
#: Exit codes: a result was written / the request was unreadable / the parent went away.
EXIT_OK, EXIT_REQUEST, EXIT_ORPHAN = 0, 70, 71
#: The longest text of an error message or traceback sent back.
TEXT_LIMIT = 64 << 10

_LENGTH = struct.Struct(">Q")


def _code_key(value: Any) -> Any:
    """A text that is the same for equal code in any process (``marshal`` output is not: it
    depends on reference counts, and set order on the hash seed)."""
    import types

    if isinstance(value, types.CodeType):
        fields = (
            "co_argcount", "co_posonlyargcount", "co_kwonlyargcount", "co_flags", "co_code",
            "co_names", "co_varnames", "co_freevars", "co_cellvars", "co_filename", "co_name",
            "co_qualname", "co_firstlineno", "co_linetable", "co_exceptiontable",
        )  # fmt: skip
        consts = tuple(_code_key(c) for c in value.co_consts)
        return ("code", tuple(repr(getattr(value, f, None)) for f in fields), consts)
    if isinstance(value, frozenset):
        return ("frozenset", tuple(sorted(repr(_code_key(v)) for v in value)))
    if isinstance(value, tuple):
        return ("tuple", tuple(_code_key(v) for v in value))
    return (type(value).__name__, repr(value))


def code_hash(fn: Any) -> str:
    """The sha256 of the code of the plain function ``fn``, the same in every process."""
    return hashlib.sha256(repr(_code_key(fn.__code__)).encode("utf-8")).hexdigest()


def _read_exact(stream: IO[bytes], size: int) -> bytes:
    data = stream.read(size)
    if data is None or len(data) != size:
        raise EOFError("the request ended early")
    return data


def read_frame(stream: IO[bytes]) -> bytes:
    """One length-prefixed frame of ``stream``."""
    (size,) = _LENGTH.unpack(_read_exact(stream, _LENGTH.size))
    return _read_exact(stream, size)


def frame(data: bytes) -> bytes:
    """``data`` with its 8-byte length in front."""
    return _LENGTH.pack(len(data)) + data


def _watch_parent(stream: IO[bytes]) -> None:
    """Exit at once when stdin ends: the parent closed it or died."""

    def watch() -> None:
        try:
            while stream.read(1 << 16):
                pass
        except Exception:  # noqa: S110 - any read error means the parent is gone too
            pass
        os._exit(EXIT_ORPHAN)

    threading.Thread(target=watch, name="vt-lookahead-parent", daemon=True).start()


def _result_stream() -> IO[bytes]:
    """The stream the result goes to: the original stdout. File descriptor 1 and
    ``sys.stdout`` are pointed at stderr, so anything the alpha prints goes there."""
    result = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return result


# ---- the panel ------------------------------------------------------------------------------


def build_panel(header: dict[str, Any], body: bytes) -> Any:
    """The panel of ``services.check_process.encode_panel``; its bytes are checked again, and a
    row count other than the header's is refused."""
    from vector_trading import _core

    panel = _core._panel_from_bytes(body, header["interval"])
    if len(panel) != header["rows"]:
        raise ValueError(f"the panel has {len(panel)} rows, not {header['rows']}")
    return panel


# ---- the loads ------------------------------------------------------------------------------


def _load_module(entry: dict[str, Any]) -> None:
    """Run the module text the parent verified as the module ``entry["name"]``."""
    import importlib.util

    name, path = entry["name"], entry["file"]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None:
        raise ImportError(f"cannot make a module {name} for {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        exec(compile(entry["text"], path, "exec", dont_inherit=True), module.__dict__)  # noqa: S102 - the parent's own module
    except BaseException:
        sys.modules.pop(name, None)
        raise


def _resolve(module: str, qualname: str) -> Any:
    target: Any = sys.modules[module]
    for part in qualname.split("."):
        target = getattr(target, part)
    return target


def _same_function(found: Any, want: str, what: str) -> Any:
    from vector_trading.errors import ConfigError

    if not callable(found) or getattr(found, "__code__", None) is None or code_hash(found) != want:
        raise ConfigError(
            f"{what} is not the function the parent process registered: its module changed "
            "since it was imported. Restart the program, then run the check again."
        )
    return found


def _register_alpha(entry: dict[str, Any]) -> None:
    from vector_trading.host import registry

    name = entry["name"]
    known = registry.ALPHAS.get(name)
    if known is not None and code_hash(known.fn) == entry["hash"]:
        return
    fn = _same_function(_resolve(entry["module"], entry["qualname"]), entry["hash"], name)
    registry.ALPHAS.pop(name, None)
    registry.register_alpha(
        name,
        entry["description"],
        data=entry["data"],
        lookback=entry["lookback"],
        tags=tuple(entry["tags"]),
    )(fn)


def _register_operator(entry: dict[str, Any]) -> None:
    from vector_trading import ta

    name = entry["name"]
    custom: dict[str, Any] = vars(ta)["CUSTOM"]
    known = custom.get(name)
    if known is not None and code_hash(known) == entry["hash"]:
        return
    fn = _same_function(_resolve(entry["module"], entry["qualname"]), entry["hash"], name)
    if known is not None:
        custom.pop(name)
        vars(ta).pop(name, None)
        if name in ta.__all__:
            ta.__all__.remove(name)
    ta.register_ta(name)(fn)


def _stand_in(name: str, reason: str) -> Callable[..., Any]:
    """An operator that raises when it is used."""

    def missing(*_args: Any, **_kwargs: Any) -> Any:
        from vector_trading.errors import ConfigError

        raise ConfigError(f"'{name}' cannot be used in the look-ahead check: {reason}")

    return missing


def _alpha_stand_in(name: str, reason: str) -> Callable[..., Any]:
    """An alpha that raises when it is used; it takes only ``df``, so it registers."""

    def missing(df: Any) -> Any:
        from vector_trading.errors import ConfigError

        raise ConfigError(f"'{name}' cannot be used in the look-ahead check: {reason}")

    return missing


def _replay(header: dict[str, Any]) -> Any:
    """Load the parent's alphas again and return the alpha to evaluate."""
    from vector_trading import ta
    from vector_trading.host import combine, registry

    target = header["target"]
    chosen: Any = None
    for entry in header["modules"]:
        _load_module(entry)
    for index, entry in enumerate(header["sources"]):
        if entry["unsafe"]:
            registry._grant_unsafe_imports()
        found = registry.load_source(entry["text"], entry["file"], unsafe_imports=entry["unsafe"])
        if entry["register"]:
            for spec in found:
                registry.ALPHAS[spec.name] = spec
        if target["kind"] == "source" and target["index"] == index:
            chosen = next((s for s in found if s.name == target["name"]), None)
    for entry in header["alphas"]:
        _register_alpha(entry)
    for entry in header["operators"]:
        _register_operator(entry)
    for name, reason in header["missing_alphas"].items():
        if name not in registry.ALPHAS:
            registry.register_alpha(name)(_alpha_stand_in(name, reason))
    for name, reason in header["missing_operators"].items():
        if name not in vars(ta)["CUSTOM"]:
            ta.register_ta(name)(_stand_in(name, reason))
    if target["kind"] == "registered":
        chosen = registry.get_alpha(target["name"])
    elif target["kind"] == "blend":
        chosen = combine.combined_spec(target["weights"], normalize=target["normalize"])
    if chosen is None:
        from vector_trading.errors import AlphaNotFoundError

        raise AlphaNotFoundError(f"loading the alpha again registered no alpha '{target['name']}'.")
    return chosen


# ---- the evaluation -------------------------------------------------------------------------


def _error(exc: BaseException) -> dict[str, Any]:
    details = getattr(exc, "details", None)
    trace = details.get("traceback") if isinstance(details, dict) else None
    if not isinstance(trace, str):
        trace = "".join(traceback.format_exception(exc))
    return {
        "error": {
            "type": type(exc).__name__,
            "message": str(exc)[:TEXT_LIMIT],
            "traceback": trace[-TEXT_LIMIT:],
        }
    }


def evaluate_request(header: dict[str, Any], body: bytes) -> dict[str, Any]:
    """The result object of one request (an error is a result too)."""
    from vector_trading.host import child_limits
    from vector_trading.host.evaluate import evaluate

    try:
        child_limits.apply(header.get("limits") or {})
        spec = _replay(header)
        panel = build_panel(header["panel"], body)
        began = time.perf_counter()
        weights = evaluate(spec, panel, header["params"])
        seconds = time.perf_counter() - began
        return {"dtype": weights.dtype, "weights": weights.to_list(), "seconds": seconds}
    except Exception as exc:
        return _error(exc)


def main() -> None:
    """Run one request from stdin; the result goes to the original stdout."""
    stdin = sys.stdin.buffer
    result = _result_stream()
    try:
        header = json.loads(read_frame(stdin))
        body = read_frame(stdin)
    except Exception:
        os._exit(EXIT_REQUEST)
    _watch_parent(stdin)
    out = evaluate_request(header, body)
    result.write(json.dumps(out, separators=(",", ":")).encode("utf-8"))
    result.flush()
    os._exit(EXIT_OK)


def bootstrap() -> None:
    """Set ``sys.path`` from the first line of stdin (the parent's), then run :func:`main`."""
    sys.path[:] = json.loads(sys.stdin.buffer.readline())
    main()


if __name__ == "__main__":
    bootstrap()
