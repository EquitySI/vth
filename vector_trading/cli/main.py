"""``vth``: the command line of Vector Trading Harness and the only interface of the core.

Text is the default output; ``--json`` prints one envelope and ``--ndjson`` prints events
(Spec 28). This module builds the command tree and imports nothing heavy: the compiled engine
and the services load when a command runs.
"""

import copy
import importlib
import inspect
import sys
import types
from typing import Any

import typer
from typer.core import TyperGroup

from vector_trading.cli import runner
from vector_trading.cli.commands import (
    alerts,
    alphas,
    backtests,
    bots,
    chat,
    connectors,
    core,
    data,
    data_cache,  # noqa: F401  (adds "data cache" to the data group on import)
    data_markets,  # noqa: F401  (adds "data markets" to the data group on import)
    data_sql,  # noqa: F401  (adds "data sql" and "data export" on import)
    departments,
    examples,
    export,
    jobs,
    live,
    nodes,
    paper,
    plugins,
    profiles,
    remote,
    research,
    runs,
    schedule_runs,
    schedules,
    serve,
    strategies,
    worker,
)
from vector_trading.cli.commands import exec as exec_
from vector_trading.product import ALIAS_UNTIL, LEGACY_PROG, PRODUCT, PROG


class _RootGroup(TyperGroup):
    """The root group: each parameter of the tree builds its coercion on its first value."""

    def __init__(self, **attrs: Any) -> None:
        super().__init__(**attrs)
        _defer_coercion(self)


def _defer_coercion(command: Any) -> None:
    """Gives every single-value Typer parameter of ``command`` and its subcommands, and each
    ``--help`` option, a :class:`_FirstValue` in place of the coercion Typer would build first.

    Typer builds a parameter's coercion, a pydantic ``TypeAdapter``, when the parameter is first
    processed, even for a value of ``None`` that the coercion returns untouched; the first
    adapter imports pydantic, which costs a run such as ``vth version`` more than its own work.
    Only a Typer whose internals behave as :func:`_typer_internals` checks is changed, and only a
    parameter :func:`_defer_param` accepts; any other Typer or parameter keeps its own coercion.
    """
    internals = _typer_internals()
    if internals is None:
        return
    build, typer_param = internals

    def defer(param: Any) -> None:
        _defer_param(param, build, typer_param)

    def help_option_of(get_help_option: Any) -> Any:
        """The command's ``--help`` option, made on its first use: deferred as well."""

        def get(ctx: Any) -> Any:
            option = get_help_option(ctx)
            if option is not None:
                defer(option)
            return option

        return get

    def walk(node: Any) -> None:
        for param in node.params:
            defer(param)
        if callable(getattr(node, "get_help_option", None)):
            node.get_help_option = help_option_of(node.get_help_option)
        for sub in getattr(node, "commands", {}).values():
            walk(sub)

    walk(command)


def _typer_internals() -> tuple[Any, Any] | None:
    """``(build_runtime_param, _TyperParameter)`` when this Typer has the behaviour the deferral
    relies on, else ``None``: ``build_runtime_param`` takes one descriptor, a parameter has
    ``get_runtime_param``, ``RuntimeParam.coerce`` answers ``None`` for a single-value parameter
    without coercing it (checked by calling it), and no coercion class replaces ``coerce``."""
    try:
        coercion = importlib.import_module("typer._coercion")
        typer_param = importlib.import_module("typer.core")._TyperParameter
        build = coercion.build_runtime_param
        runtime = coercion.RuntimeParam
        arguments = list(inspect.signature(build).parameters.values())
        positional = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        if len(arguments) != 1 or arguments[0].kind not in positional:
            return None
        if not callable(getattr(typer_param, "get_runtime_param", None)):
            return None
        kinds = [k for k in vars(coercion).values() if isinstance(k, type)]
        if any(issubclass(k, runtime) and k is not runtime and "coerce" in vars(k) for k in kinds):
            return None
        if not _answers_none_untouched(runtime):
            return None
    except Exception:  # any other Typer keeps its own coercion
        return None
    return build, typer_param


def _answers_none_untouched(runtime: Any) -> bool:
    """Whether ``runtime.coerce`` returns ``None`` for the value ``None`` of a single-value
    parameter without calling the coercion itself (a call to it raises here)."""

    class Probe(runtime):  # type: ignore[misc]
        def _coerce_value(self, *args: Any, **kwargs: Any) -> Any:
            raise LookupError("coerced")

    probe = object.__new__(Probe)
    single = types.SimpleNamespace(multiple=False, nargs=1)
    return probe.coerce(None, param=single, ctx=None) is None


def _defer_param(param: Any, build: Any, typer_param: Any) -> None:
    """Gives ``param`` a :class:`_FirstValue` when it is a single-value Typer parameter with a
    type descriptor and no coercion built yet, and keeps it only when ``get_runtime_param``
    hands it back; otherwise ``param`` is left as it was."""
    try:
        if not isinstance(param, typer_param) or "_runtime_param" not in vars(param):
            return
        if param._runtime_param is not None or not hasattr(param, "type_descriptor"):
            return
        if param.multiple is not False or param.nargs != 1:
            return
        deferred = _FirstValue(param, build)
        param._runtime_param = deferred
        if param.get_runtime_param() is not deferred and param._runtime_param is deferred:
            param._runtime_param = None
    except Exception:  # a parameter this check cannot read keeps its own coercion
        if "_runtime_param" in vars(param) and isinstance(param._runtime_param, _FirstValue):
            param._runtime_param = None


class _FirstValue:
    """The coercion of one parameter until its first value that is not ``None``: ``None``
    stays ``None`` (as Typer's own coercion answers it, see :func:`_answers_none_untouched`);
    any other value, and any other use, builds Typer's own coercion of the parameter, keeps it
    on the parameter and hands the call to it unchanged."""

    __slots__ = ("_build", "_param")

    def __init__(self, param: Any, build: Any) -> None:
        self._param = param
        self._build = build

    def _own(self) -> Any:
        built = self._build(self._param.type_descriptor)
        self._param._runtime_param = built
        return built

    def coerce(self, value: Any, *args: Any, **kwargs: Any) -> Any:
        if value is None:
            return None
        return self._own().coerce(value, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._own(), name)


app = typer.Typer(
    name=PROG,
    help=f"{PRODUCT}: backtest alphas, manage data and run paper trading.",
    no_args_is_help=True,
    add_completion=False,
    cls=_RootGroup,
)

core.add(app)
backtests.add(app)
alerts.add(app)
alphas.add(app)
profiles.add(app)
runs.add(app)
research.add(app)
strategies.add(app)
data.add(app)
serve.add(app)
paper.add(app)
chat.add(app)
remote.add(app)
jobs.add(app)
nodes.add(app)
bots.add(app)
schedules.add(bots.bots_app)
schedule_runs.add(schedules.schedules_app)
departments.add(app)
connectors.add(app)
live.add(app)
exec_.add(app)
export.add(app)
examples.add(app)
plugins.add(app)
worker.add(app)


def root_command() -> Any:
    """The command object of the whole tree (the gateway runs commands through it)."""
    return typer.main.get_command(app)


def app_for(argv: list[str]) -> typer.Typer:
    """The root app with only the top-level command or group that ``argv`` starts with.

    Building a command reads the signature of every function under it, so a run builds only the
    branch it uses. Anything else gets the whole tree: no arguments, an option first (``--help``)
    or a name that is not registered, so help and errors stay those of the full app.
    """
    if not argv or argv[0].startswith("-"):
        return app
    name = argv[0]
    commands = [
        c
        for c in app.registered_commands
        if (c.name or typer.main.get_command_name(getattr(c.callback, "__name__", ""))) == name
    ]
    groups = [g for g in app.registered_groups if g.name == name]
    if len(commands) + len(groups) != 1:
        return app
    branch = copy.copy(app)
    branch.registered_commands = commands
    branch.registered_groups = groups
    # Typer turns an app of one command into that command; a callback keeps it a group, as the
    # whole tree is, so ``vth version`` still parses as the group ``vth`` and its command.
    branch.info = copy.copy(app.info)
    branch.info.callback = _no_root_work
    return branch


def _no_root_work() -> None:
    """The callback of a branch app: the root group does nothing of its own."""


def main() -> None:
    """Console entry point: install the cancel handlers, then run."""
    import os
    import signal
    import time

    if sys.argv[1:2] == ["--vt-lookahead-child"]:  # one check evaluation (frozen app only)
        from vector_trading.host import lookahead_child

        lookahead_child.bootstrap()
        return
    if sys.argv[1:2] == ["--vt-sql-child"]:  # one SQL query (frozen app only)
        from vector_trading.services import data_sql as sql_service

        sql_service.child_main()
        return

    from vector_trading.services.bots import guard

    # Names and messages are not always ASCII (Vietnamese symbols); the default console encoding
    # on Windows would fail on them.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    def on_signal(signum: int, _frame: object) -> None:
        runner.cancel_current()
        if signum == signal.SIGINT and getattr(on_signal, "hit", False):
            raise SystemExit(runner.EXIT_CANCELLED)
        on_signal.hit = True  # type: ignore[attr-defined]

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    argv = sys.argv[1:]
    started_at = time.perf_counter()
    guard.enforce(argv, os.environ)
    exit_code = 0
    try:
        app_for(argv)(prog_name=PROG)
    except SystemExit as exc:
        if exc.code is None:
            exit_code = 0
        elif isinstance(exc.code, int):
            exit_code = exc.code
        else:
            exit_code = 1
        raise
    except BaseException:
        exit_code = 1
        raise
    finally:
        guard.record_command(argv, os.environ, exit_code, started_at)


def legacy_main() -> None:
    """The old command name: one notice on a terminal, then :func:`main` (Spec 36 section 3.1)."""
    args = sys.argv[1:]
    if sys.stderr.isatty() and "--json" not in args and "--ndjson" not in args:
        notice = f"{LEGACY_PROG} is now {PROG}; the {LEGACY_PROG} command stops working in"
        typer.echo(f"{notice} {ALIAS_UNTIL}.", err=True)
    main()


if __name__ == "__main__":
    main()
