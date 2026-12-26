"""``vth``: the command line of Vector Trading Harness and the only interface of the core.

Text is the default output; ``--json`` prints one envelope and ``--ndjson`` prints events
(Spec 28). A run imports only the command modules of the word it names, as the generated
:mod:`vector_trading.cli.command_index` lists them; :func:`root_command` builds the whole tree for
the gateway, the worker, dispatch and the scope checks. The compiled engine and the services load
when a command runs.
"""

import copy
import importlib
import inspect
import sys
import threading
import types
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

import typer
from typer.core import TyperCommand, TyperGroup

from vector_trading.cli import runner
from vector_trading.product import ALIAS_UNTIL, LEGACY_PROG, PRODUCT, PROG

if TYPE_CHECKING:
    from vector_trading.cli.command_index import Entry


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
    stays ``None`` (as Typer's own coercion answers it, see :func:`_answers_none_untouched`),
    and so does a plain default (:func:`_plain_default`); any other value, and any other use,
    builds Typer's own coercion of the parameter, keeps it on the parameter and hands the call to
    it unchanged."""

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
        if _plain_default(self._param, value, kwargs.get("ctx")):
            return value
        return self._own().coerce(value, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._own(), name)


_PLAIN = (str, int, float, bool)


def _plain_default(param: Any, value: Any, ctx: Any) -> bool:
    """Whether ``value`` is the parameter's own default, a ``str``, ``int``, ``float`` or ``bool``
    of exactly the declared type, inside its range if it has one, with no choice, path, file,
    parser or click type: Typer's coercion would hand it back unchanged, so it needs no pydantic
    adapter."""
    try:
        if type(value) not in _PLAIN or ctx is None:
            return False
        source = ctx.get_parameter_source(param.name)
        if getattr(source, "name", None) != "DEFAULT":
            return False
        descriptor = param.type_descriptor
        if descriptor.annotation is not type(value):
            return False
        if descriptor.is_choice or descriptor.is_path or descriptor.is_file:
            return False
        info = descriptor.parameter_info
        if descriptor.is_ranged and not _inside(value, info):
            return False
        if getattr(info, "parser", None) is not None:
            return False
        return getattr(info, "click_type", None) is None
    except Exception:  # a Typer whose descriptor reads otherwise keeps its own coercion
        return False


def _inside(value: Any, info: Any) -> bool:
    """Whether ``value`` lies in the closed range of ``info`` (``min``, ``max``)."""
    if getattr(info, "min_open", False) or getattr(info, "max_open", False):
        return False
    low, high = info.min, info.max
    return (low is None or value >= low) and (high is None or value <= high)


class _LazyRootGroup(_RootGroup):
    """The root group of a run that names no command of the index (no arguments, ``--help``, an
    unknown word): every word of ``command_index`` stands in as a placeholder with the short
    help of the real command, so help, usage errors and their suggestions read as those of the
    whole tree. A placeholder the run resolves after all (``vth -- version``) is built first."""

    def __init__(self, **attrs: Any) -> None:
        super().__init__(**attrs)
        built = dict(self.commands)
        ordered: dict[str, Any] = {}
        for word, entry in _index().COMMANDS.items():
            ordered[word] = built.pop(word, None) or _placeholder(word, entry)
        ordered.update(built)
        self.commands = ordered

    def resolve_command(self, ctx: Any, args: list[str]) -> Any:
        if args and isinstance(self.commands.get(args[0]), _Placeholder):
            self.commands[args[0]] = _built(args[0])
        return super().resolve_command(ctx, args)


class _Placeholder(TyperCommand):
    """A word of the index that is not built: it carries only what the root help shows."""


def _index() -> Any:
    """The generated index, imported here so that a broken one never stops
    ``scripts/export_cli_commands.py``, which writes it from :func:`root_command`."""
    return importlib.import_module("vector_trading.cli.command_index")


def _placeholder(word: str, entry: "Entry") -> _Placeholder:
    return _Placeholder(
        name=word,
        callback=None,
        help=entry.help,
        short_help=entry.short_help,
        hidden=entry.hidden,
        deprecated=entry.deprecated,
        rich_help_panel=entry.panel,
    )


_app = typer.Typer(
    name=PROG,
    help=f"{PRODUCT}: backtest alphas, manage data and run paper trading.",
    no_args_is_help=True,
    add_completion=False,
    cls=_RootGroup,
)

#: Each command module and how it joins the tree, in the order of the whole tree: the Typer app
#: its ``add`` takes (``"app"`` is the root, ``"bots.bots_app"`` the ``bots_app`` of the module
#: ``bots``), or ``None`` for a module that adds its commands to another module's group when it
#: is imported. A word's modules are all imported before any of them is added, as they were when
#: this module imported every one of them.
STEPS: tuple[tuple[str, str | None], ...] = (
    ("core", "app"),
    ("backtests", "app"),
    ("alerts", "app"),
    ("activity", "app"),
    ("alphas", "app"),
    ("profiles", "app"),
    ("runs", "app"),
    ("research", "app"),
    ("strategies", "app"),
    ("data", "app"),
    ("data_cache", None),
    ("data_markets", None),
    ("data_sql", None),
    ("serve", "app"),
    ("paper", "app"),
    ("chat", "app"),
    ("usage", "app"),
    ("remote", "app"),
    ("jobs", "app"),
    ("nodes", "app"),
    ("bots", "app"),
    ("schedules", "bots.bots_app"),
    ("schedule_runs", "schedules.schedules_app"),
    ("departments", "app"),
    ("connectors", "app"),
    ("live", "app"),
    ("exec", "app"),
    ("export", "app"),
    ("examples", "app"),
    ("plugins", "app"),
    ("worker", "app"),
)

_PACKAGE = "vector_trading.cli.commands"
_LOCK = threading.RLock()
_installed: set[str] = set()
#: id of each registered command or group of the root app -> the position of the step that
#: added it, so the root lists its words in the order of the whole tree whatever was built first.
_rank: dict[int, int] = {}


def _target(path: str) -> typer.Typer:
    if path == "app":
        return _app
    module, attribute = path.split(".")
    found = getattr(importlib.import_module(f"{_PACKAGE}.{module}"), attribute)
    if not isinstance(found, typer.Typer):
        raise TypeError(f"{path} is not a Typer app")
    return found


def install(modules: Iterable[str]) -> None:
    """Imports the named command modules and adds each to the tree once, in the tree's order."""
    wanted = set(modules)
    with _LOCK:
        todo = [(i, s) for i, s in enumerate(STEPS) if s[0] in wanted and s[0] not in _installed]
        loaded = {name: importlib.import_module(f"{_PACKAGE}.{name}") for _, (name, _t) in todo}
        for position, (name, target) in todo:
            if target is not None:
                known = {id(c) for c in [*_app.registered_commands, *_app.registered_groups]}
                loaded[name].add(_target(target))
                for info in [*_app.registered_commands, *_app.registered_groups]:
                    if id(info) not in known:
                        _rank[id(info)] = position
            _installed.add(name)
        if todo:
            _app.registered_commands.sort(key=lambda c: _rank.get(id(c), len(STEPS)))
            _app.registered_groups.sort(key=lambda g: _rank.get(id(g), len(STEPS)))


def _whole() -> typer.Typer:
    """The root app with every command module added; the registry is then complete."""
    with _LOCK:
        install(name for name, _ in STEPS)
        runner.REGISTRY.complete = True
    return _app


def __getattr__(name: str) -> Any:
    """``app``: the root app of the whole tree, built on first use."""
    if name == "app":
        return _whole()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


runner.REGISTRY.fill = _whole


def root_command() -> Any:
    """The command object of the whole tree (the gateway runs commands through it)."""
    return typer.main.get_command(_whole())


def command_word(argv: list[str]) -> str | None:
    """The word ``argv`` names after the options every command takes (``--json``, ``--home
    PATH``, ...), or ``None`` when the next argument is another option or there is none."""
    i = 0
    while i < len(argv):
        token = argv[i]
        name = token.split("=", 1)[0]
        takes_value = _index().ROOT_OPTIONS.get(name)
        if takes_value is None:
            return None if token.startswith("-") else token
        i += 2 if takes_value and "=" not in token else 1
    return None


def _words(app: typer.Typer) -> dict[str, Any]:
    """Name -> registered command or group of ``app``'s top level."""
    found: dict[str, Any] = {}
    for c in app.registered_commands:
        found[c.name or typer.main.get_command_name(getattr(c.callback, "__name__", ""))] = c
    for g in app.registered_groups:
        if g.name:
            found[g.name] = g
    return found


def app_for(argv: list[str]) -> typer.Typer:
    """The root app with only the top-level command or group that ``argv`` names.

    The word's command modules are imported first (``command_index.COMMANDS``), and building
    a command reads the signature of every function under it, so a run builds only the branch it
    uses. A run that names no word of the index (no arguments, ``--help``, an unknown word) gets
    the root alone, whose words stand in from the index (:class:`_LazyRootGroup`).
    """
    word = command_word(argv)
    entry = _index().COMMANDS.get(word) if word is not None else None
    if word is None or entry is None:
        return _branch([], [], _LazyRootGroup)
    install(entry.modules)
    found = _words(_app).get(word)
    if found is None:
        return _branch([], [], _LazyRootGroup)
    if isinstance(found, typer.models.TyperInfo):
        return _branch([], [found], None)
    return _branch([found], [], None)


def _branch(commands: list[Any], groups: list[Any], cls: type[TyperGroup] | None) -> typer.Typer:
    branch = copy.copy(_app)
    branch.registered_commands = commands
    branch.registered_groups = groups
    # Typer turns an app of one command into that command; a callback keeps it a group, as the
    # whole tree is, so ``vth version`` still parses as the group ``vth`` and its command.
    branch.info = copy.copy(_app.info)
    branch.info.callback = _no_root_work
    if cls is not None:
        branch.info.cls = cls
    return branch


def _built(word: str) -> Any:
    """The real command of ``word``, built as a branch of its own."""
    group = typer.main.get_command(app_for([word]))
    return group.commands[word]  # type: ignore[attr-defined]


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
    run: dict[str, Any] = {"prog_name": PROG}
    if argv[:1] == ["--version"]:  # an alias of ``vth version``
        argv = ["version", *argv[1:]]
        run["args"] = argv
    started_at = time.perf_counter()
    guard: Any = None
    if os.environ.get("VT_BOT_ID"):  # the guard does nothing for a person's own run
        # The scopes read every registered command: register them all, without building the
        # command objects of the whole tree.
        _whole()
        guard = importlib.import_module("vector_trading.services.bots.guard")
        guard.enforce(argv, os.environ)
    exit_code = 0
    try:
        app_for(argv)(**run)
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
        if guard is not None:
            guard.record_command(argv, os.environ, exit_code, started_at)


def legacy_main() -> None:
    """The old command name: one notice on a terminal, then :func:`main` (Spec 36 section 3.1)."""
    args = sys.argv[1:]
    if sys.stderr.isatty() and "--json" not in args and "--ndjson" not in args:
        notice = f"{LEGACY_PROG} is now {PROG}; the {LEGACY_PROG} command stops working in"
        typer.echo(f"{notice} {ALIAS_UNTIL}.", err=True)
    main()


if __name__ == "__main__":
    # Run the module's own copy, so the tree and the registry live in one place.
    from vector_trading.cli.main import main as _main

    _main()
