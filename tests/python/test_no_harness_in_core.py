"""The core names no chat harness (Spec 29 section 10, Spec 41 section 1.1).

Every file below ``vector_trading/`` is read. A name of a harness is a fault in a comment, in a
name of the code and in a text, also when the text is put together (``"cla" + "ude"``,
``"".join(...)``, ``chr(...)``) or when a comparison asks for a part of it
(``name.startswith("cla")``). What may hold a name is data, and ``DATA`` lists it: one file, one
key and the very values.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import pytest

from vector_trading.services import plugin_starter

ROOT: Final = Path(__file__).resolve().parents[2]
CORE: Final = ROOT / "vector_trading"

#: The names with a form of their own: found in any place, in any case.
_LONG: Final = r"claude|codex|devin|grok|opencode|qwen|antigravity|oh[-_ ]?my[-_ ]?pi"
#: The short ones are whole words, or a part of a name such as ``OmpDriver`` and ``run_pi``.
_SHORT: Final = (
    r"(?<![A-Za-z])(?:(?:[Aa]gy|[Oo]mp|[Pp]i)(?![a-z])|(?:AGY|OMP|PI)(?![A-Za-z]))"
    r"|(?<=[a-z])(?:Agy|Omp|Pi)(?![a-z])"
)
NAME: Final = re.compile(rf"(?i:{_LONG})|{_SHORT}")
#: What a comparison may not ask for: the names, and every part of three letters and more that one
#: of them begins or ends with. ``open``, ``code`` and ``dev`` are words of their own.
WHOLE: Final = (
    "claude", "codex", "agy", "devin", "grok", "omp", "opencode", "pi", "qwen",
    "antigravity", "claude-code", "oh-my-pi", "qwen-code",
)  # fmt: skip
_WORDS: Final = frozenset({"open", "code", "-code", "ode", "pen", "dev", "gravity", "anti"})
PARTS: Final = (
    frozenset(
        part
        for name in WHOLE
        for size in range(3, len(name) + 1)
        for part in (name[:size], name[-size:])
    )
    - _WORDS
)

#: The only data of the core that holds a name: ``{file: {key: values}}``. A key of a JSON file is
#: its path, without the numbers of a list; one of a Python file is the name it is assigned to and
#: the key of the table.
_ROWS: Final = plugin_starter.rows()
DATA: Final[dict[str, dict[str, frozenset[str]]]] = {
    "services/plugin_starter.json": {
        "items.plugin": frozenset(r.plugin for r in _ROWS if r.kind == "harness"),
        "items.provides": frozenset(n for r in _ROWS if r.kind == "harness" for n in r.provides),
        "items.programs": frozenset(n for r in _ROWS if r.kind == "harness" for n in r.provides),
        "items.line": frozenset(r.line for r in _ROWS if r.kind == "harness"),
    },
    "services/bots/legacy_defaults.py": {"LEGACY_FATHER_SKILLS.manage-bots": frozenset({"*"})},
    **{
        f"services/bots/templates/{name}/template.json": {"harness": frozenset({harness})}
        for harness, names in {
            "claude": (
                "cio", "compliance", "execution-trader", "paper-trader", "performance-analyst",
                "portfolio-manager", "research-analyst", "risk-manager", "risk-officer",
            ),
            "codex": ("backtester", "data-engineer", "data-steward", "quant-researcher"),
            "pi": ("operations",),
        }.items()
        for name in names
    },
}  # fmt: skip
#: The model of a template goes with its harness, and two are called after one.
for _name, _model in {
    "backtester": "GPT Codex",
    "data-engineer": "GPT Codex",
    "data-steward": "GPT Codex",
    "quant-researcher": "GPT Codex",
    "operations": "Pi large",
}.items():
    DATA[f"services/bots/templates/{_name}/template.json"]["model"] = frozenset({_model})


# ---- what a text of Python code is, also when it is put together ------------------------------

_METHODS: Final = frozenset(
    {"capitalize", "casefold", "format", "join", "lower", "lstrip", "removeprefix", "removesuffix",
     "replace", "rstrip", "strip", "swapcase", "title", "upper", "decode", "encode"}
)  # fmt: skip


class _Unknown(Exception):
    """The value is known only when the program runs."""


def _value(node: ast.AST, known: dict[str, ast.AST], depth: int = 0) -> Any:
    """The value of an expression made of constants, or :class:`_Unknown`."""
    if depth > 40:
        raise _Unknown

    def of(part: ast.AST) -> Any:
        return _value(part, known, depth + 1)

    match node:
        case ast.Constant():
            return node.value
        case ast.Name() if node.id in known:
            return of(known[node.id])
        case ast.Tuple() | ast.List():
            return [of(part) for part in node.elts]
        case ast.JoinedStr():
            return "".join(str(of(part)) for part in node.values)
        case ast.FormattedValue() if node.format_spec is None:
            return of(node.value)
        case ast.BinOp(op=ast.Add() | ast.Mod() | ast.Mult()):
            left, right = of(node.left), of(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Mod) and isinstance(left, str):
                return left % (tuple(right) if isinstance(right, list) else right)
            raise _Unknown
        case ast.Subscript():
            part = node.slice
            if isinstance(part, ast.Slice):
                ends = [None if e is None else of(e) for e in (part.lower, part.upper, part.step)]
                return of(node.value)[slice(*ends)]
            return of(node.value)[of(part)]
        case ast.UnaryOp(op=ast.USub()):
            return -of(node.operand)
        case ast.Call(func=ast.Name(id="chr" | "str" | "reversed" | "bytes" as made)) if node.args:
            given = of(node.args[0])
            if made == "reversed":
                return list(given)[::-1]
            return {"chr": chr, "str": str, "bytes": bytes}[made](given)
        case ast.Call(func=ast.Attribute(attr=method)) if method in _METHODS:
            return getattr(of(node.func.value), method)(*(of(arg) for arg in node.args))
        case ast.Call(func=ast.Attribute(attr="fromhex")) if node.args:
            return bytes.fromhex(of(node.args[0]))
    raise _Unknown


def _text(node: ast.AST, known: dict[str, ast.AST]) -> str | None:
    try:
        value = _value(node, known)
    except Exception:  # whatever an expression does that is no text
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value if isinstance(value, str) else None


def _known(tree: ast.AST) -> dict[str, ast.AST]:
    """What each name stands for that is assigned once in the whole file."""
    found: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, []).append(node.value)
        elif (
            isinstance(node, ast.AnnAssign | ast.NamedExpr)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            found.setdefault(node.target.id, []).append(node.value)
    return {name: values[0] for name, values in found.items() if len(values) == 1}


def _asked(node: ast.AST) -> list[ast.AST]:
    """The operands of a comparison, and of what asks for a part of a text."""
    match node:
        case ast.Compare():
            return [node.left, *node.comparators]
        case ast.Call(func=ast.Attribute(attr="startswith" | "endswith" | "find" | "index")):
            return list(node.args)
        case ast.Call(func=ast.Attribute(value=ast.Name(id="re"))):
            return list(node.args[:1])
        case ast.MatchValue():
            return [node.value]
    return []


def _each(node: ast.AST) -> Iterator[ast.AST]:
    """The operand, or the members of a list of operands."""
    if isinstance(node, ast.Tuple | ast.List | ast.Set):
        yield from node.elts
    elif isinstance(node, ast.Dict):
        yield from (key for key in node.keys if key is not None)
    else:
        yield node


def _keyed(tree: ast.Module) -> Iterator[tuple[str, ast.AST]]:
    """``(key of DATA, its value)`` of each assignment at the top of a file."""
    for node in tree.body:
        if not isinstance(node, ast.Assign | ast.AnnAssign):
            continue
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        if not isinstance(target, ast.Name) or node.value is None:
            continue
        yield target.id, node.value
        if isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values, strict=True):
                if isinstance(key, ast.Constant):
                    yield f"{target.id}.{key.value}", value


def python_faults(source: str, allowed: dict[str, frozenset[str]]) -> list[tuple[int, str]]:
    """``(line, what)`` of each name of a harness in a Python file."""
    tree = ast.parse(source)
    free: set[int] = set()
    for key, value in _keyed(tree):
        if key in allowed:
            free |= set(range(value.lineno, (value.end_lineno or value.lineno) + 1))
    found = {
        (number, hit.group())
        for number, line in enumerate(source.splitlines(), 1)
        for hit in NAME.finditer(line)
    }
    known = _known(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.expr) and (made := _text(node, known)) is not None:
            found |= {(node.lineno, hit.group()) for hit in NAME.finditer(made)}
        for operand in _asked(node):
            for part in _each(operand):
                text = _text(part, known)
                if text is not None and text.lower() in PARTS:
                    found.add((part.lineno, text))  # type: ignore[attr-defined]
    return sorted((line, what) for line, what in found if line not in free)


# ---- the other files ---------------------------------------------------------------------------


def _leaves(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """``(key path, text)`` of every text of a JSON document, and of every key."""
    if isinstance(value, dict):
        for key, inner in value.items():
            under = f"{path}.{key}" if path else str(key)
            yield f"{under}#", str(key)
            yield from _leaves(inner, under)
    elif isinstance(value, list):
        for inner in value:
            yield from _leaves(inner, path)
    elif isinstance(value, str):
        yield path, value


def json_faults(source: str, allowed: dict[str, frozenset[str]]) -> list[tuple[int, str]]:
    return [
        (0, f"{path}: {text}")
        for path, text in _leaves(json.loads(source))
        if NAME.search(text) and text not in allowed.get(path, ())
    ]


def text_faults(source: str) -> list[tuple[int, str]]:
    return [
        (number, hit.group())
        for number, line in enumerate(source.splitlines(), 1)
        for hit in NAME.finditer(line)
    ]


def faults_of(path: Path, allowed: dict[str, frozenset[str]]) -> list[tuple[int, str]]:
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # a picture
        return []
    if path.suffix == ".py":
        return python_faults(source, allowed)
    if path.suffix == ".json":
        return json_faults(source, allowed)
    return text_faults(source)


def _files() -> list[Path]:
    """The files of the core. What a build leaves is not one, and neither is the bundle record,
    which an image or the desktop app fills."""
    left = {"__pycache__", "node_modules"}
    return [
        path
        for path in sorted(CORE.rglob("*"))
        if path.is_file()
        and not left & set(path.parts)
        and path.suffix not in {".so", ".pyd", ".pyc", ".dylib"}
        and path != CORE / "bundled_plugins.json"
    ]


def test_the_core_names_no_harness() -> None:
    files = _files()
    assert len(files) > 500, "the files of the core were not found"
    found = [
        f"{name}:{line}: {what}"
        for path in files
        for name in [path.relative_to(CORE).as_posix()]
        for line, what in [*faults_of(path, DATA.get(name, {})), *_named(name)]
    ]
    assert not found, f"{len(found)} places name a harness:\n" + "\n".join(found)


def _named(name: str) -> list[tuple[int, str]]:
    """The name of the file itself."""
    return [(0, f"the file name {hit.group()}") for hit in NAME.finditer(name)]


def test_each_row_of_the_data_is_used() -> None:
    """A list that is wider than the data hides the next name."""
    for name, keys in DATA.items():
        path = CORE / name
        for key, values in keys.items():
            rest = {k: v for k, v in keys.items() if k != key}
            assert faults_of(path, rest), f"{name}: nothing needs the key {key}"
            if path.suffix == ".json":
                held = {
                    text for at, text in _leaves(json.loads(path.read_text("utf-8"))) if at == key
                }
                assert values <= held, f"{name}: {key} holds other values"


def test_every_harness_of_the_list_is_looked_for() -> None:
    for row in _ROWS:
        if row.kind == "harness":
            assert set(row.provides) <= set(WHOLE)
            assert all(NAME.search(word) for word in (*row.provides, row.plugin))


@pytest.mark.parametrize(
    "source",
    [
        "x = 'claude'",
        "x = 'cla' + 'ude'",
        "x = ''.join(['co', 'dex'])",
        "x = ''.join(('o', 'm', 'p'))",
        "x = 'c%sex' % 'od'",
        "x = '{}{}'.format('gr', 'ok')",
        "a = 'dev'\nx = f'{a}in'",
        "x = chr(112) + 'i'",
        "x = 'edualc'[::-1]",
        "x = 'xdevinx'[1:6]",
        "x = 'QW'.lower() + 'en'",
        "x = bytes.fromhex('61 67 79').decode()",
        "x = bytes([112, 105]).decode()",
        "def claude_events(): ...",
        "class OmpDriver: ...",
        "run_pi()",
        "x = f(pi=1)",
        "# as pi does it",
        "if name.startswith('cla'): ...",
        "if name.startswith(('x', 'devi')): ...",
        "if name[:3] == 'gro': ...",
        "if name in ('qwe', 'x'): ...",
        "if name in {'agy': 1}: ...",
        "if name.endswith('dex'): ...",
        "match name:\n    case 'omp':\n        pass",
        "import re\nre.match('cod', name)",
    ],
)
def test_a_name_is_found_however_it_is_written(source: str) -> None:
    assert python_faults(source, {})


@pytest.mark.parametrize(
    "source",
    [
        "x = 'open'\nif x == 'open': ...",
        "pick = 'compile the company pipeline'",
        "if kind == 'code': ...",
        "x = 'api' + 'key'",
        "raise SystemExit('stop it')",
        "# a topic, a copy, a pipe and a spin",
        "x = 'codec'",
        "PIN, PID, PIPE = 'pin', 'pid', 'dev'",
        "if version == 'dev': ...",
    ],
)
def test_an_ordinary_word_is_no_name(source: str) -> None:
    assert not python_faults(source, {})


def test_the_data_of_one_key_does_not_free_the_next() -> None:
    source = "A = {'one': 'use claude',\n 'two': 'use claude'}\nB = 'claude'\n"
    assert python_faults(source, {"A.one": frozenset({"*"})}) == [(2, "claude"), (3, "claude")]
    body = json.dumps({"items": [{"plugin": "equitysi/codex", "line": "codex"}], "harness": "pi"})
    allowed = {"items.plugin": frozenset({"equitysi/codex"}), "harness": frozenset({"claude"})}
    assert [what for _, what in json_faults(body, allowed)] == ["items.line: codex", "harness: pi"]
