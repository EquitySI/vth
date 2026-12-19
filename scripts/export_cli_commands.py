"""Write the list of CLI commands the clients may run (the allow-list of the desktop app) and the
index of the top-level words that ``vth`` reads to import only the modules a run names.

Usage: python scripts/export_cli_commands.py [ALLOWLIST [INDEX]]
(defaults: apps/desktop/src-tauri/allowlist.json and vector_trading/cli/command_index.py)
Tests keep both files in sync with the command tree.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer

from vector_trading.cli import main as cli_main
from vector_trading.cli.runner import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "apps" / "desktop" / "src-tauri" / "allowlist.json"
INDEX = ROOT / "vector_trading" / "cli" / "command_index.py"
PACKAGE = "vector_trading.cli.commands."
#: The parameters ``runner.cmd`` gives every command.
SHARED_PARAMS = ("json_out", "ndjson_out", "home", "quiet")
LINE = 100

HEADER = '''"""The top-level words of ``vth``: written by ``scripts/export_cli_commands.py``, do not edit.

``vth`` imports only the command modules of the word a run names and renders the root help from
the short help kept here. ``tests/cli/test_command_index.py`` keeps this file equal to the tree.
"""

from typing import NamedTuple


class Entry(NamedTuple):
    """One top-level word: the command modules that build it and what the root help shows."""

    modules: tuple[str, ...]
    help: str | None
    short_help: str | None
    hidden: bool
    deprecated: bool
    panel: str | None


'''


def build() -> str:
    cli_main.root_command()  # imports every command module
    rows = [
        {"name": s.name, "stream": s.stream}
        for s in sorted(REGISTRY.values(), key=lambda s: s.name)
        if s.gateway
    ]
    return json.dumps(rows, indent=2) + "\n"


def _modules_of(typer_app: typer.Typer, found: set[str]) -> None:
    """The modules of every callback under ``typer_app``, and those that hold it by name."""
    for module in sys.modules.values():
        name = getattr(module, "__name__", "")
        if name.startswith(PACKAGE) and any(v is typer_app for v in vars(module).values()):
            found.add(name)
    for callback in (typer_app.registered_callback, typer_app.info):
        function = getattr(callback, "callback", None)
        if function is not None:
            found.add(function.__module__)
    for command in typer_app.registered_commands:
        if command.callback is not None:
            found.add(command.callback.__module__)
    for group in typer_app.registered_groups:
        if group.typer_instance is not None:
            _modules_of(group.typer_instance, found)
        if group.callback is not None:
            found.add(group.callback.__module__)


def _word_modules() -> dict[str, tuple[str, ...]]:
    """Top-level word -> the modules of :data:`cli_main.STEPS` that build it, in step order."""
    app = cli_main._whole()
    steps = [name for name, _ in cli_main.STEPS]
    out: dict[str, tuple[str, ...]] = {}
    for word, info in cli_main._words(app).items():
        found: set[str] = set()
        if isinstance(info, typer.models.TyperInfo):
            if info.typer_instance is not None:
                _modules_of(info.typer_instance, found)
            if info.callback is not None:
                found.add(info.callback.__module__)
        elif info.callback is not None:
            found.add(info.callback.__module__)
        short = {m.removeprefix(PACKAGE) for m in found if m.startswith(PACKAGE)}
        out[word] = tuple(s for s in steps if s in short)
    return out


def _root_options() -> dict[str, bool]:
    """The options of :data:`SHARED_PARAMS` (from the ``version`` command) -> takes a value."""
    command = cli_main.root_command().commands["version"]
    options: dict[str, bool] = {}
    for param in command.params:
        if param.name in SHARED_PARAMS:
            for opt in param.opts:
                options[opt] = not param.is_flag
    return dict(sorted(options.items()))


def _lit(value: Any) -> str:
    """``value`` as Python source the way ``ruff format`` writes it (double quotes)."""
    if isinstance(value, str):
        text = repr(value)
        if text.startswith("'") and '"' not in value:
            text = '"' + text[1:-1].replace("\\'", "'") + '"'
        return text
    if isinstance(value, tuple):
        items = ", ".join(_lit(v) for v in value)
        return f"({items},)" if len(value) == 1 else f"({items})"
    return repr(value)


def _line(text: str) -> str:
    return text if len(text) <= LINE else f"{text}  # noqa: E501"


def build_index() -> str:
    root = cli_main.root_command()
    modules = _word_modules()
    lines = [HEADER.rstrip("\n"), "", ""]
    lines.append(
        "#: The options every command takes, which may come before its word -> takes a value."
    )
    lines.append("ROOT_OPTIONS: dict[str, bool] = {")
    for option, takes_value in _root_options().items():
        lines.append(f"    {_lit(option)}: {takes_value!r},")
    lines.append("}")
    lines.append("")
    lines.append("#: Word -> its entry, in the order of the root help.")
    lines.append("COMMANDS: dict[str, Entry] = {")
    for word, command in root.commands.items():
        fields: dict[str, Any] = {
            "modules": modules.get(word, ()),
            "help": command.help,
            "short_help": command.short_help,
            "hidden": command.hidden,
            "deprecated": command.deprecated,
            "panel": getattr(command, "rich_help_panel", None),
        }
        for key, value in fields.items():
            if isinstance(value, typer.models.DefaultPlaceholder):  # Typer's unset value
                fields[key] = value.value
        lines.append(f"    {_lit(word)}: Entry(")
        for key, value in fields.items():
            lines.append(_line(f"        {key}={_lit(value)},"))
        lines.append("    ),")
    lines.append("}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    index = Path(sys.argv[2]) if len(sys.argv) > 2 else INDEX
    target.write_text(build())
    print(f"wrote {target}")
    index.write_text(build_index())
    print(f"wrote {index}")
