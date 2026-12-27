"""The command runner: output modes, the JSON envelope, error codes, events and cancellation.

Every ``vth`` command is a function ``fn(env, ...) -> Result`` registered with :func:`cmd`. The
decorator gives it ``--json``, ``--ndjson``, ``--home`` and ``--quiet``, runs it, and prints text
(default), one JSON envelope, or JSON events (Spec 28 section 2, Spec 13 section 3).

The same runner serves the gateway: :func:`run_in_process` runs a command without printing and
returns its envelope, so a browser or an app gets exactly what ``--json`` prints.

This module must stay light: ``vth --help`` imports it, and the compiled extension and the
services are imported only when a command runs (Spec 28 CLI-04). It does not use
``from __future__ import annotations`` because Typer reads real annotation objects.
"""

import dataclasses
import functools
import inspect
import json
import math
import os
import sys
import threading
from collections.abc import Callable, Iterator, MutableMapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.fence import refuse_alpha_code
from vector_trading.product import PROG

#: Exit codes (Spec 13 section 3.4); 5 is a retryable connector or venue failure (Spec 33 C6).
EXIT_OK, EXIT_USER, EXIT_BUG, EXIT_CHECK, EXIT_CANCELLED, EXIT_RETRY = 0, 1, 2, 3, 4, 5

#: Error class name -> (error code, exit code).
ERROR_CODES: dict[str, tuple[str, int]] = {
    "ConfigError": ("CONFIG_ERROR", EXIT_USER),
    "ProfileValidationError": ("PROFILE_INVALID", EXIT_USER),
    "DataError": ("DATA_ERROR", EXIT_USER),
    "NotFound": ("DATA_ERROR", EXIT_USER),
    "AlphaNotFoundError": ("ALPHA_NOT_FOUND", EXIT_USER),
    "DuplicateAlphaError": ("ALPHA_DUPLICATE", EXIT_USER),
    "AlphaImportError": ("ALPHA_IMPORT", EXIT_USER),
    "AlphaOutputError": ("ALPHA_OUTPUT", EXIT_USER),
    "AlphaError": ("ALPHA_ERROR", EXIT_USER),
    "BannedMethodError": ("BANNED_METHOD", EXIT_USER),
    "StoreError": ("STORE_ERROR", EXIT_USER),
    "PaperError": ("PAPER_ERROR", EXIT_USER),
    "StrategyInvalid": ("STRATEGY_INVALID", EXIT_USER),
    "StrategyNotFound": ("STRATEGY_NOT_FOUND", EXIT_USER),
    "StrategyGate": ("STRATEGY_GATE", EXIT_USER),
    "BotNotFound": ("BOT_NOT_FOUND", EXIT_USER),
    "BotExists": ("BOT_EXISTS", EXIT_USER),
    "BotInvalid": ("BOT_INVALID", EXIT_USER),
    "BotLimit": ("BOT_LIMIT", EXIT_USER),
    "BotForbidden": ("BOT_FORBIDDEN", EXIT_USER),
    "BotConfirmRequired": ("BOT_CONFIRM_REQUIRED", EXIT_USER),
    "BotConflict": ("BOT_CONFLICT", EXIT_USER),
    "BotBusy": ("BOT_BUSY", EXIT_USER),
    "SqlError": ("SQL_ERROR", EXIT_USER),
    "DepartmentNotFound": ("DEPARTMENT_NOT_FOUND", EXIT_USER),
    "DepartmentExists": ("DEPARTMENT_EXISTS", EXIT_USER),
    "DepartmentNotEmpty": ("DEPARTMENT_NOT_EMPTY", EXIT_USER),
    "ScheduleNotFound": ("SCHEDULE_NOT_FOUND", EXIT_USER),
    "ScheduleExists": ("SCHEDULE_EXISTS", EXIT_USER),
    "ScheduleInvalid": ("SCHEDULE_INVALID", EXIT_USER),
    "ScheduleLimit": ("SCHEDULE_LIMIT", EXIT_USER),
    "ScheduleBusy": ("SCHEDULE_BUSY", EXIT_USER),
    "CommandNotFound": ("COMMAND_NOT_FOUND", EXIT_USER),
    "CommandChanged": ("COMMAND_CHANGED", EXIT_USER),
    "CommandInvalid": ("COMMAND_INVALID", EXIT_USER),
    "CommandInUse": ("COMMAND_IN_USE", EXIT_USER),
    "SecretMissing": ("SECRET_MISSING", EXIT_USER),
    "LookaheadBiasError": ("LOOKAHEAD", EXIT_CHECK),
    "CancelledError": ("CANCELLED", EXIT_CANCELLED),
}


@dataclass
class Result:
    """What a command returns: the schema name, the JSON data and an optional text form."""

    schema: str
    data: Any
    #: Text for the default mode. A callable is only called in text mode.
    text: str | Callable[[], str] | None = None
    #: Exit code when the command ran but its verdict is "not ok" (for example a failed check).
    exit_code: int = EXIT_OK
    warnings: list[str] = field(default_factory=list)


@dataclass
class Shared:
    """Objects a long-running host (the gateway) shares between calls."""

    settings: Any
    store: Any = None
    #: Builds the HTTP client of a download (tests inject a mock transport).
    http_factory: Callable[[Any, Callable[[str], None] | None], Any] | None = None
    #: Anything else a host wants to hand to commands (for example live feed registries).
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Call:
    """How one invocation is run."""

    mode: str = "text"  # text | json | ndjson
    quiet: bool = False
    capture: bool = False  # in-process: return the envelope instead of printing
    emit: Callable[[dict[str, Any]], None] | None = None
    cancel: Any = None
    stdin: str | None = None
    shared: Shared | None = None
    #: True once the gateway's HTTP caller has disconnected (``None`` outside the gateway).
    gone: Callable[[], bool] | None = None
    #: Who runs the call, for the account trail (Spec 33 section 14.6): ``device:<device id>`` for
    #: a paired device through the gateway. ``None``: the bot of ``VT_BOT_ID``, else ``user``.
    actor: str | None = None


_CALL: ContextVar[Call | None] = ContextVar("vt_cli_call", default=None)

#: Commands whose ``--profile`` may name a file outside the profiles directory on the local
#: command line (Spec 07 section 6).
LOCAL_PROFILE_COMMANDS = frozenset({"backtest", "compare", "optimize", "paper start"})

#: The ``--profile`` a person typed for the running command (see :func:`local_profile`).
_LOCAL_PROFILE: ContextVar[str | None] = ContextVar("vt_cli_local_profile", default=None)


def local_profile() -> str | None:
    """The ``--profile`` the person at this terminal typed for the running command, else None.

    It is set only by :func:`cmd` for a command of :data:`LOCAL_PROFILE_COMMANDS` that runs as
    this process's own command line, with no gateway call, no ``VT_BOT_ID``, in the foreground
    of its terminal (:func:`_leads_terminal`), and only when the value is in this process's
    argv. The gateway, the server and its job threads, a bot and every process another program
    starts get None, so their profile paths stay inside the profiles directory.
    """
    return _LOCAL_PROFILE.get()


def _leads_terminal() -> bool:
    """True when this process leads the foreground process group of its controlling terminal.

    A shell with job control gives each command line its own process group and puts it in the
    foreground. A child that another program starts stays in that program's group, and a child
    started in a new session has no terminal. Windows has no process groups: always False.
    """
    if os.name != "posix":
        return False
    try:
        tty = os.open("/dev/tty", os.O_RDONLY | os.O_NOCTTY)
    except OSError:
        return False
    try:
        return os.getpgrp() == os.getpid() == os.tcgetpgrp(tty)
    except OSError:
        return False
    finally:
        os.close(tty)


def _typed_local(forms: tuple[str, ...]) -> bool:
    """True when a person typed one of ``forms`` on this terminal as a word of the command line.

    It needs no gateway call, no ``VT_BOT_ID``, one of ``forms`` in this process's own argv and
    this process in the foreground of its terminal (:func:`_leads_terminal`). Every caller check
    of a path the caller names (``--profile``, ``--instruments``, ``--source``, ``@file``) is
    this one.
    """
    if _CALL.get() is not None or os.environ.get("VT_BOT_ID"):
        return False
    typed = sys.argv[1:]
    if not any(form in typed for form in forms):
        return False
    return _leads_terminal()


def _typed_profile(name: str, kwargs: dict[str, Any]) -> str | None:
    """The ``--profile`` of a command a person started on this terminal, else None."""
    profile = kwargs.get("profile")
    if name not in LOCAL_PROFILE_COMMANDS or not isinstance(profile, str):
        return None
    forms = (profile, f"--profile={profile}", f"-p{profile}")
    return profile if _typed_local(forms) else None


class Registry(MutableMapping[str, "CommandSpec"]):
    """Name -> spec of the registered commands. A run of ``vth`` registers only the commands of
    the word it names, so ``complete`` is ``False`` until the whole tree is built (``cli.main``
    sets it); reading a registry that is not complete first builds the whole tree with ``fill``,
    so a reader never sees a part of it. Registering never fills it."""

    def __init__(self) -> None:
        self._specs: dict[str, CommandSpec] = {}
        self.complete = False
        #: Builds the whole tree (set by ``cli.main``); ``None`` leaves the registry as it is.
        self.fill: Callable[[], Any] | None = None

    def _whole(self) -> dict[str, "CommandSpec"]:
        if not self.complete and self.fill is not None:
            self.fill()
        return self._specs

    def __getitem__(self, name: str) -> "CommandSpec":
        return self._whole()[name]

    def __setitem__(self, name: str, spec: "CommandSpec") -> None:
        self._specs[name] = spec

    def __delitem__(self, name: str) -> None:
        del self._specs[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._whole())

    def __len__(self) -> int:
        return len(self._whole())

    def __repr__(self) -> str:
        return f"Registry({self._specs!r}, complete={self.complete})"


#: Name -> spec of every registered command (``"data list"``), for the gateway and the docs test.
REGISTRY = Registry()


@dataclass(frozen=True)
class CommandSpec:
    name: str
    schema: str
    stream: bool
    gateway: bool
    help: str


class Env:
    """What a command gets: settings, the store, progress, events and the cancel token."""

    def __init__(self, call: Call, home: Path | None, command: str) -> None:
        self.call = call
        self.command = command
        self._home = home
        self._settings: Any = None
        self._store: Any = None
        self._cancel: Any = call.cancel
        self._last_percent = 0.0

    @property
    def mode(self) -> str:
        return self.call.mode

    @property
    def settings(self) -> Any:
        if self._settings is None:
            if self.call.shared is not None:
                self._settings = self.call.shared.settings
            else:
                from vector_trading.services.settings import load_settings

                env = dict(os.environ)
                if self._home is not None:
                    for key in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_DB_PATH"):
                        env.pop(key, None)
                    env["VT_HOME"] = str(self._home)
                self._settings = load_settings(env).ensure()
        return self._settings

    @property
    def store(self) -> Any:
        if self._store is None:
            shared = self.call.shared
            if shared is not None and shared.store is not None:
                self._store = shared.store
            else:
                from vector_trading.services.store import Store

                self._store = Store(self.settings.db_path)
        return self._store

    @property
    def shared(self) -> Shared | None:
        return self.call.shared

    @property
    def actor(self) -> str:
        """Who runs this command: the call's actor, else ``bot:<VT_BOT_ID>``, else ``user``.

        A ``VT_BOT_ID`` that is not a bot id is ``bot:unknown``, so no odd text reaches a file.
        """
        if self.call.actor:
            return self.call.actor
        bot = os.environ.get("VT_BOT_ID", "").strip()
        if not bot:
            return "user"
        from vector_trading.connectors.trail import ACTORS  # not at module level: ``--help``

        actor = f"bot:{bot}"
        return actor if ACTORS.fullmatch(actor) else "bot:unknown"

    @property
    def gone(self) -> Callable[[], bool] | None:
        """Whether the gateway's caller has left; ``None`` when no caller can leave unseen."""
        return self.call.gone

    @property
    def cancel(self) -> Any:
        """The ``CancelToken`` of this call (created on first use)."""
        if self._cancel is None:
            from vector_trading import _core

            self._cancel = _core.CancelToken()
            _CURRENT_TOKENS.append(self._cancel)
            if _cancel_requested:  # a signal came before the token existed
                self._cancel.cancel()
        return self._cancel

    def http(self) -> Any:
        """The HTTP client factory result for sources, when a host injected one."""
        shared = self.call.shared
        if shared is not None and shared.http_factory is not None:
            return shared.http_factory(self.cancel, None)
        return None

    def stdin_text(self) -> str:
        """The text the command reads from standard input (or the gateway's ``stdin``)."""
        if self.call.stdin is not None:
            return self.call.stdin
        return sys.stdin.read()

    # -- events -------------------------------------------------------------------------------

    def event(self, name: str, **fields: Any) -> None:
        """Send one event: a JSON line with ``--ndjson``, to the host in the gateway."""
        payload = {"event": name, **fields}
        if self.call.emit is not None:
            self.call.emit(payload)
        elif self.call.mode == "ndjson":
            _write_line(payload)

    def notice(self, message: str) -> None:
        """A message for the person (stderr) that also appears as a ``notice`` event."""
        if self.call.mode == "ndjson" or self.call.emit is not None:
            self.event("notice", message=message)
        elif not self.call.quiet:
            typer.echo(message, err=True)

    def progress(self, stage: str, percent: float, label: str = "", **info: Any) -> None:
        """Report progress. ``percent`` never goes down and reaches 100 only in the result."""
        percent = round(min(max(percent, self._last_percent), 99.9), 1)
        self._last_percent = percent
        if self.call.mode == "ndjson" or self.call.emit is not None:
            self.event("progress", **{**info, "stage": stage, "label": label, "percent": percent})
        elif not self.call.quiet and sys.stderr.isatty():
            filled = int(percent / 5)
            bar = "#" * filled + "-" * (20 - filled)
            sys.stderr.write(f"\r[{bar}] {percent:5.1f}%  {label[:40]:<40}")
            sys.stderr.flush()

    def finish_progress(self) -> None:
        if self.call.mode == "text" and not self.call.quiet and sys.stderr.isatty():
            sys.stderr.write("\r" + " " * 72 + "\r")
            sys.stderr.flush()


_CURRENT_TOKENS: list[Any] = []
#: Set by :func:`cancel_current`: a token made after the signal is cancelled as it is made.
_cancel_requested = False


def cancel_current() -> None:
    """Cancel the running command (called by the signal handler). A signal that comes before the
    command has made its token is kept: :attr:`Env.cancel` cancels the token when it makes it."""
    global _cancel_requested
    _cancel_requested = True
    for token in _CURRENT_TOKENS:
        token.cancel()


# -- output ---------------------------------------------------------------------------------------


def _clean(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    return value


def _default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, set | frozenset):
        return sorted(value)
    return str(value)


def dumps(value: Any) -> str:
    """The compact JSON text of a value (NaN becomes null, datetimes are ISO UTC)."""
    return json.dumps(_clean(value), default=_default, separators=(",", ":"), ensure_ascii=False)


def _write_line(payload: Any) -> None:
    sys.stdout.write(dumps(payload) + "\n")
    sys.stdout.flush()


def _native(value: Any) -> Any:
    """A JSON-native copy of an error detail: containers are kept, other objects become text."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _native(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_native(v) for v in value]
    return str(value)


_DECLARING = frozenset(
    {"ActRefused", "ChatFileError", "ConnectorError", "DispatchError", "ExecutionError"}
)


def _declared_code(exc: BaseException) -> tuple[str, int] | None:
    """The ``code`` and ``exit_code`` an error declares (Spec 33 section 6, Spec 35 section 13).

    Matched by class name so that ``vth --help`` does not import the connector or execution
    packages. A connector error and an ``EXEC_*`` error both carry their own code and exit.
    """
    if not any(base.__name__ in _DECLARING for base in type(exc).__mro__):
        return None
    code = getattr(exc, "code", None)
    exit_code = getattr(exc, "exit_code", None)
    if isinstance(code, str) and isinstance(exit_code, int) and not isinstance(exit_code, bool):
        return code, exit_code
    return None


def error_info(exc: BaseException) -> tuple[dict[str, Any], int]:
    """The ``error`` object of an exception and the exit code it maps to.

    ``details`` keeps JSON-native values (numbers, lists, objects) as they are (Spec 33 C5). A
    connector whose plugin is not installed is named with its plugin (Spec 37 section 16.2).
    """
    if str(getattr(exc, "code", "")).startswith("CONNECTOR_"):
        from vector_trading.services.plugin_starter import connector_error

        exc = connector_error(exc)
    name = type(exc).__name__
    code, exit_code = ERROR_CODES.get(name, ("INTERNAL", EXIT_BUG))
    declared = _declared_code(exc)
    if declared is not None:
        code, exit_code = declared
    elif name not in ERROR_CODES:
        for base in type(exc).__mro__[1:]:
            if base.__name__ in ERROR_CODES:
                code, exit_code = ERROR_CODES[base.__name__]
                break
    details = {str(k): _native(v) for k, v in (getattr(exc, "details", {}) or {}).items()}
    error: dict[str, Any] = {"code": code, "message": str(exc), "details": details}
    if "problems" not in details:
        problems = [
            _native(p) if isinstance(p, dict) else str(p)
            for p in getattr(exc, "problems", []) or []
        ]
        if problems:
            error["details"] = {**details, "problems": problems}
    return error, exit_code


def _or_panic(*classes: type[BaseException]) -> tuple[type[BaseException], ...]:
    """``classes`` plus PyO3's ``PanicException``, the class a Rust panic is raised as.

    That class derives from ``BaseException``, so ``except Exception`` misses it (Spec 25 section
    9). It is read from the extension only when that is already loaded (a panic can come from
    nowhere else), so this imports nothing; an empty tuple matches no exception.
    """
    panic = getattr(sys.modules.get("vector_trading._core"), "_PanicException", None)
    if isinstance(panic, type) and issubclass(panic, BaseException):
        return (*classes, panic)
    return classes


def _error_of(exc: BaseException) -> tuple[dict[str, Any], int]:
    """The error and exit code of a caught exception; a bug also gets its class (and traceback)."""
    error, code = error_info(exc)
    if code == EXIT_BUG:
        extra = {"type": type(exc).__name__}
        if os.environ.get("VT_DEBUG"):
            import traceback

            extra["traceback"] = traceback.format_exc()
        error["details"] = {**error["details"], **extra}
    return error, code


def error_envelope(error: dict[str, Any]) -> dict[str, Any]:
    return {"ok": False, "schema": "vt.error.v1", "error": error}


def _text_error(error: dict[str, Any]) -> str:
    lines = [f"Error [{error['code']}]: {error['message']}"]
    for problem in error.get("details", {}).get("problems", []):
        if isinstance(problem, dict) and "message" in problem:
            field_name = problem.get("field")
            prefix = f"{field_name}: " if field_name else ""
            lines.append(f"  - {prefix}{problem['message']}")
        else:
            lines.append(f"  - {problem}")
    return "\n".join(lines)


def _text_of(result: Result) -> str:
    text = result.text() if callable(result.text) else result.text
    if text is None:
        text = render.generic(result.data)
    extra = "\n".join(render.warning(w) for w in result.warnings)
    return render.join(text, extra)


# -- the decorator --------------------------------------------------------------------------------

_JSON = Annotated[bool, typer.Option("--json", help="Print one JSON document instead of text.")]
_NDJSON = Annotated[
    bool, typer.Option("--ndjson", help="Print one JSON event per line (long commands).")
]
_HOME = Annotated[
    Path | None,
    typer.Option("--home", help="Data directory (default: VT_HOME or the current directory)."),
]
_QUIET = Annotated[bool, typer.Option("--quiet", help="No progress on stderr.")]


def cmd(
    app: typer.Typer,
    name: str,
    schema: str,
    *,
    group: str = "",
    stream: bool = False,
    gateway: bool = True,
    help: str | None = None,
) -> Callable[[Callable[..., Result]], Callable[..., Any]]:
    """Register ``fn(env, ...) -> Result`` as a command of ``app`` (qualified by ``group``)."""
    qualified = f"{group} {name}".strip()

    def decorate(fn: Callable[..., Result]) -> Callable[..., Any]:
        doc = help or (inspect.getdoc(fn) or "").split("\n")[0]
        signature = inspect.signature(fn)
        params = list(signature.parameters.values())[1:]  # the first one is the env
        extra = [
            inspect.Parameter(
                "json_out", inspect.Parameter.POSITIONAL_OR_KEYWORD, default=False, annotation=_JSON
            ),
            inspect.Parameter(
                "ndjson_out",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                default=False,
                annotation=_NDJSON,
            ),
            inspect.Parameter(
                "home", inspect.Parameter.POSITIONAL_OR_KEYWORD, default=None, annotation=_HOME
            ),
            inspect.Parameter(
                "quiet", inspect.Parameter.POSITIONAL_OR_KEYWORD, default=False, annotation=_QUIET
            ),
        ]

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            json_out = kwargs.pop("json_out", False)
            ndjson_out = kwargs.pop("ndjson_out", False)
            home = kwargs.pop("home", None)
            quiet = kwargs.pop("quiet", False)
            base = _CALL.get() or Call()
            if ndjson_out and not stream:
                raise typer.BadParameter(f"'{qualified}' does not stream; use --json.")
            mode = "ndjson" if ndjson_out else "json" if json_out else base.mode
            call = dataclasses.replace(base, mode=mode, quiet=quiet or base.quiet)
            env = Env(call, home, qualified)
            local = _LOCAL_PROFILE.set(_typed_profile(qualified, kwargs))
            try:
                return _execute(fn, env, qualified, args, kwargs)
            finally:
                _LOCAL_PROFILE.reset(local)

        wrapper.__signature__ = signature.replace(  # type: ignore[attr-defined]
            parameters=[*params, *extra]
        )
        wrapper.__annotations__ = {p.name: p.annotation for p in [*params, *extra]}
        wrapper.__doc__ = doc
        app.command(name=name, help=doc)(wrapper)
        REGISTRY[qualified] = CommandSpec(qualified, schema, stream, gateway, doc)
        return wrapper

    return decorate


def _watch_cancel_file(env: Env) -> Callable[[], None]:
    """Cancel the command when the file named by ``VT_CANCEL_FILE`` appears.

    A signal cannot cancel a command on Windows, so the desktop app and the terminal UI cancel
    by creating this file on every system. Returns a function that stops the watcher."""
    path = os.environ.get("VT_CANCEL_FILE")
    if not path or env.call.capture:
        return lambda: None
    stop = threading.Event()

    def watch() -> None:
        while not stop.wait(0.2):
            if os.path.exists(path):
                env.cancel.cancel()
                return

    threading.Thread(target=watch, name="vt-cancel-watch", daemon=True).start()
    return stop.set


def _execute(
    fn: Callable[..., Result], env: Env, name: str, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> Any:
    call = env.call
    stop_watch = _watch_cancel_file(env)
    if call.mode == "ndjson":
        env.event("start", command=name)
    try:
        refuse_alpha_code(f"the command '{name}'")  # Spec 11 section 4.2
        result = fn(env, *args, **kwargs)
    except (typer.Exit, typer.Abort, typer.BadParameter):
        raise
    except KeyboardInterrupt:
        cancelled: dict[str, Any] = {"code": "CANCELLED", "message": "cancelled", "details": {}}
        return _fail(env, cancelled, EXIT_CANCELLED)
    except _or_panic(Exception) as exc:
        error, code = _error_of(exc)
        return _fail(env, error, code)
    finally:
        stop_watch()
        env.finish_progress()
        if env._cancel is not None and env._cancel in _CURRENT_TOKENS:
            _CURRENT_TOKENS.remove(env._cancel)
    envelope: dict[str, Any] = {"ok": True, "schema": result.schema, "data": result.data}
    if result.warnings:
        envelope["warnings"] = result.warnings
    if call.capture:
        return envelope
    if call.mode == "json":
        typer.echo(dumps(envelope))
    elif call.mode == "ndjson":
        _write_line({"event": "result", **envelope})
    else:
        text = _text_of(result)
        if text:
            typer.echo(text)
    if result.exit_code:
        raise typer.Exit(result.exit_code)
    return None


def _fail(env: Env, error: dict[str, Any], code: int) -> Any:
    call = env.call
    envelope = error_envelope(error)
    if call.capture:
        return envelope
    if call.mode == "json":
        typer.echo(dumps(envelope))
    elif call.mode == "ndjson":
        if error["code"] == "CANCELLED":
            _write_line({"event": "cancelled", "message": error["message"]})
        _write_line({"event": "error", **envelope})
    else:
        typer.echo(_text_error(error), err=True)
    raise typer.Exit(code)


# -- in-process execution (the gateway) -----------------------------------------------------------


def resolve(argv: list[str]) -> CommandSpec | None:
    """The registered command an argv starts with (the longest match), if any."""
    words = [w for w in argv if not w.startswith("-")][:3]
    for size in (3, 2, 1):
        key = " ".join(words[:size])
        if len(words) >= size and key in REGISTRY:
            return REGISTRY[key]
    return None


def run_in_process(
    root: Any,
    argv: list[str],
    *,
    shared: Shared,
    emit: Callable[[dict[str, Any]], None] | None = None,
    cancel: Any = None,
    stdin: str | None = None,
    gone: Callable[[], bool] | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Run ``vth <argv>`` without printing and return its ``--json`` envelope.

    ``actor`` is who runs it, for the account trail (``Call.actor``). Only commands registered
    with ``gateway=True`` run. A failure of any kind is an envelope
    with ``ok: false``; this function does not raise for a bad command.
    """
    spec = resolve(argv)
    if spec is None:
        error = {
            "code": "USAGE",
            "message": f"unknown command: {' '.join(argv[:2])}",
            "details": {},
        }
        return error_envelope(error)
    if not spec.gateway:
        error = {
            "code": "USAGE",
            "message": f"'{spec.name}' is not available through the gateway.",
            "details": {},
        }
        return error_envelope(error)
    if any(a in ("--help", "-h") for a in argv):
        return error_envelope(
            {
                "code": "USAGE",
                "message": "help is not available through the gateway.",
                "details": {},
            }
        )
    call = Call(
        mode="json",
        quiet=True,
        capture=True,
        emit=emit,
        cancel=cancel,
        stdin=stdin,
        shared=shared,
        gone=gone,
        actor=actor,
    )
    token = _CALL.set(call)
    try:
        out = root.main(args=list(argv), prog_name=PROG, standalone_mode=False)
    except typer.Exit:
        return error_envelope({"code": "USAGE", "message": "the command exited", "details": {}})
    except Exception as exc:  # click usage errors come in several classes across Typer versions
        if hasattr(exc, "format_message"):
            message = exc.format_message()
            return error_envelope({"code": "USAGE", "message": message, "details": {}})
        raise
    except _or_panic() as exc:
        return error_envelope(_error_of(exc)[0])
    finally:
        _CALL.reset(token)
    if isinstance(out, dict):
        return out
    return error_envelope(
        {"code": "INTERNAL", "message": "the command returned nothing", "details": {}}
    )
