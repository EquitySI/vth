"""The HARD-CODE, SECRET and Python-only scans of the community checker (Spec 41 section 17, rules
``HC-*``, ``SEC-*`` and ``PY-ONLY`` of ``rules.py``).

Text in, findings out: no disk, network, clock or environment, and nothing here imports or runs the
code it reads. A secret is never echoed: a finding shows its first four characters and its length.
The scans are heuristics: they catch the honest mistake (a key pasted into a file, a home folder, a
machine on the office network), not a determined author who encodes a value.

**Allow-list** (in the checker, not editable by an entry): a secret rule passes a value only in a
file under ``tests/fixtures/`` or ``tests/data/``, and only when its line carries the mark
``vth-fixture-secret`` or the value is one of ``KNOWN_FAKES``. Hard-code host fixtures use
``*.example``, ``example.com`` and ``localhost`` inside ``tests/`` only. There is no host
allow-list and no ``noqa`` for these rules.
"""

from __future__ import annotations

import ast
import ipaddress
import math
import re
import tomllib
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.extensions.contracts import COMPILED_SUFFIXES
from vector_trading.extensions.rules import Finding

__all__ = [
    "FIXTURE_MARK",
    "KNOWN_FAKES",
    "SECRET_FILES",
    "Context",
    "Secret",
    "compiled_findings",
    "hardcode_findings",
    "redact",
    "secret_file",
    "secrets_in",
]

#: The mark on a line of a test fixture that holds a fake secret on purpose.
FIXTURE_MARK: Final = "vth-fixture-secret"
#: Published example keys (the AWS documentation's), passed inside test fixtures only. Written in
#: two parts so that this file is not itself a match.
KNOWN_FAKES: Final = frozenset(
    {"AKIA" + "IOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY"}
)
#: The names of a file that holds a secret by its nature (``SEC-FILE``).
SECRET_FILES: Final = (
    re.compile(r"\.env(?:\..+)?"),
    re.compile(r".+\.(?:pem|key|p12|pfx|kdbx)"),
    re.compile(r"id_(?:rsa|ed25519).*"),
    re.compile(r"\.netrc|\.git-credentials"),
    re.compile(r"credentials.*\.json"),
)

_FIXTURE_DIRS = ("tests/fixtures/", "tests/data/")
_DOCS = re.compile(r"(?:.+\.(?:md|txt|rst)|LICENSE.*|entry\.json|pyproject\.toml)")

_PATTERNS: Final = (
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b")),
    ("a GitHub token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("a Stripe live key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{16,}")),
    ("an sk- API key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}")),
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
    ("a JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    (
        "an Authorization header",
        re.compile(r"(?i)Authorization:\s*(?:Bearer|Basic)\s+([A-Za-z0-9._~+/=-]{20,})"),
    ),
)
_URL_PASSWORD = re.compile(r"https?://[^/\s:@\"']+:([^/\s@\"']+)@")
_URL_QUERY = re.compile(
    r"(?i)[?&](?:api[_-]?key|token|secret|signature|access[_-]?token|password)=([^&\s\"'#]{8,})"
)
_ASSIGN = re.compile(
    r"(?i)(?:api[_-]?key|secret|token|passw(?:or)?d|private[_-]?key)\s*[:=]\s*[\"']([^\"']{8,})[\"']"
)
_FIELD_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
_LITERAL = re.compile(r"([\"'`])([A-Za-z0-9+/=_-]{24,})\1")
#: One encoding's alphabet: standard base64, URL-safe base64 or hex. A text that mixes ``/`` with
#: ``-`` or ``_`` (a path, a slug) is in none of them.
_ALPHABETS = (
    re.compile(r"[A-Za-z0-9+/]+={0,2}"),
    re.compile(r"[A-Za-z0-9_-]+={0,2}"),
    re.compile(r"[0-9a-fA-F]+"),
)
_HEX_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_ENTROPY_MIN = 4.2

_HOME = re.compile(
    r"(?<![\w./\\-])(?:/home/[A-Za-z0-9._-]+|/Users/[A-Za-z0-9._-]+|/root(?![\w.-])|/mnt/[A-Za-z0-9]"
    r"|/tmp/[A-Za-z0-9._-]+|[A-Za-z]:\\{1,2}Users\\{1,2}[A-Za-z0-9._-]+)"
)
_MACHINE = re.compile(r"(?i)(?<![\w.-])((?:[a-z0-9-]+\.)+(?:local|lan|internal|corp))(?![\w.-])")
_BARE_PORT = re.compile(r"(?i)://([a-z][a-z0-9-]*):([0-9]{1,5})\b")
_IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")
_IPV6 = re.compile(r"(?i)(?<![\w:])(::1|f[cd][0-9a-f]{2}(?::[0-9a-f]{0,4}){2,7})(?![\w:])")
_URL = re.compile(r"(?i)\b(?:https?|wss?)://(?:[^/\s@\"']*@)?([a-z0-9.-]+)(?::([0-9]{1,5}))?")
_HOST_LITERAL = re.compile(
    r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|vn|co|dev|app|ai|xyz|cloud|exchange|finance)"
)
_ENV_READ = re.compile(
    r"(?:environ(?:\.get)?\s*[\[(]\s*|getenv\s*\(\s*|env::var\s*\(\s*|std::getenv\s*\(\s*)"
    r"[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']|process\.env\.([A-Za-z_][A-Za-z0-9_]*)"
)
_SECRET_NAME = re.compile(r"(?i)KEY|TOKEN|SECRET|PASSWORD|PASSWD")
_EMAIL = re.compile(r"(?<![\w.+:/-])[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
_EXAMPLE_DOMAIN = re.compile(r"(?i)(?:.+\.)?(?:example\.(?:com|org|net)|example|invalid|test)")
_JS_CALL = re.compile(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*\(")
_JS_SAFE_CALLS = frozenset({"cancelAnimationFrame", "cancelIdleCallback"})

_PROC_MODULES = frozenset({"subprocess", "socket"})
_PROC_CALLS = frozenset({"os.system", "os.popen", "eval", "exec", "pickle.loads", "pickle.load"})
_NET_MODULES = frozenset({"requests", "urllib.request", "httpx", "aiohttp", "urllib3"})
_TYPING_MODULES = frozenset({"typing", "typing_extensions"})
#: Names that can set a global or an attribute whose name the code computes.
_NAME_SETTERS = frozenset(
    {"globals", "vars", "locals", "setattr", "delattr", "exec", "eval", "compile", "__import__",
     "__builtins__", "builtins"}
)  # fmt: skip
_DUNDER_SETTERS = frozenset({"__dict__", "__setattr__", "__delattr__"})


@dataclass(frozen=True)
class Context:
    """What a scan of one entry needs to know: its type, the hosts its manifest names
    (``host`` or ``host:port``; a plugin's ``connect`` origins as hosts), the credential fields of
    ``[tool.vth]``, the core sources' ids and hosts and the core algorithms' names."""

    type: str
    hosts: frozenset[str] = frozenset()
    credentials: frozenset[str] = frozenset()
    core_sources: frozenset[str] = frozenset()
    core_hosts: frozenset[str] = frozenset()
    core_algos: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Secret:
    """A secret found on a line: the rule, the line, what it looks like and the value."""

    rule: str
    line: int
    label: str
    value: str


def redact(value: str) -> str:
    """The first four characters of ``value`` and its length; never the rest."""
    return f"{value[:4]}... ({len(value)} characters)"


def _in_tests(path: str) -> bool:
    return path.startswith("tests/") or "/tests/" in path


def _allowed(path: str, line: str, value: str) -> bool:
    fixture = path.startswith(_FIXTURE_DIRS) or any(f"/{d}" in path for d in _FIXTURE_DIRS)
    return fixture and (FIXTURE_MARK in line or value in KNOWN_FAKES)


def _entropy(text: str) -> float:
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def secret_file(name: str, data: bytes) -> bool:
    """Whether a file named ``name`` (its last path part) is a secret by its name or, for an
    ``.npmrc``, by an ``_authToken`` in it."""
    if name == ".npmrc":
        return b"_authToken" in data
    return any(pattern.fullmatch(name) for pattern in SECRET_FILES)


def _line_secrets(path: str, number: int, line: str) -> list[Secret]:
    found: list[tuple[int, int, Secret]] = []

    def add(rule: str, label: str, match: re.Match[str], group: int) -> None:
        value = match.group(group)
        start, end = match.span()
        if _allowed(path, line, value):
            return
        if any(start < e and s < end for s, e, _ in found):
            return
        found.append((start, end, Secret(rule, number, label, value)))

    for label, pattern in _PATTERNS:
        for match in pattern.finditer(line):
            add("SEC-PATTERN", label, match, 1 if pattern.groups else 0)
    for match in _URL_PASSWORD.finditer(line):
        add("SEC-URL", "a password in a URL", match, 1)
    for match in _URL_QUERY.finditer(line):
        add("SEC-URL", "a secret in a URL query", match, 1)
    for match in _ASSIGN.finditer(line):
        if not _FIELD_NAME.fullmatch(match.group(1)):
            add("SEC-ASSIGN", "a secret assigned a literal", match, 1)
    sha_file = path.rsplit("/", 1)[-1] in ("index.json", "entry.json")
    for match in _LITERAL.finditer(line):
        value = match.group(2)
        if sha_file and _HEX_SHA.fullmatch(value):
            continue
        if not any(alphabet.fullmatch(value) for alphabet in _ALPHABETS):
            continue
        has_digit = any(c.isdigit() for c in value)
        has_letter = any(c.isalpha() for c in value)
        if has_digit and has_letter and _entropy(value) >= _ENTROPY_MIN:
            add("SEC-ENTROPY", "a high-entropy string", match, 2)
    return [secret for _, _, secret in sorted(found, key=lambda item: item[0])]


def secrets_in(path: str, lines: Iterable[tuple[int, str]]) -> list[Secret]:
    """Every secret on the numbered ``lines`` of the file ``path`` (relative to the entry)."""
    out: list[Secret] = []
    for number, line in lines:
        out.extend(_line_secrets(path, number, line))
    return out


# ------------------------------------------------------------------------------ hard-coded values


def _private(text: str) -> bool:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if address.is_unspecified:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def _test_host(host: str) -> bool:
    return (
        host == "localhost"
        or host.endswith(".example")
        or _EXAMPLE_DOMAIN.fullmatch(host) is not None
    )


def _machine(host: str) -> bool:
    return _MACHINE.fullmatch(host) is not None or _private(host)


def _url_allowed(host: str, port: str | None, ctx: Context, path: str) -> bool:
    if host in ctx.hosts or (port is not None and f"{host}:{port}" in ctx.hosts):
        return True
    return _in_tests(path) and _test_host(host)


def _strings(tree: ast.AST) -> list[tuple[int, str]]:
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _bound_names(tree: ast.AST) -> Iterator[tuple[str, bool]]:
    """Every name the file binds, with whether the binding is ``from typing import
    TYPE_CHECKING`` or ``import typing`` (``typing_extensions`` too), with no ``as``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            yield node.id, False
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield node.name, False
        elif isinstance(node, ast.Global | ast.Nonlocal):
            yield from ((name, False) for name in node.names)
        elif isinstance(node, ast.arg):
            yield node.arg, False
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            yield node.name, False
        elif isinstance(node, ast.MatchMapping) and node.rest:
            yield node.rest, False
        elif isinstance(node, ast.ImportFrom):
            typing = node.module in _TYPING_MODULES and not node.level
            for alias in node.names:
                plain = typing and alias.name == "TYPE_CHECKING" and alias.asname is None
                yield alias.asname or alias.name, plain
        elif isinstance(node, ast.Import):
            for alias in node.names:
                plain = alias.name in _TYPING_MODULES and alias.asname is None
                yield alias.asname or alias.name.partition(".")[0], plain


def _can_set_names(tree: ast.AST) -> bool:
    """Whether the file can set a global or an attribute by a name it computes: it refers to
    ``globals``, ``vars``, ``locals``, ``setattr``, ``delattr``, ``exec``, ``eval``, ``compile``,
    ``__import__`` or the builtins, reads or writes ``__dict__``, ``__setattr__`` or
    ``__delattr__``, or names ``TYPE_CHECKING`` in a string, a dict key or a keyword argument, or
    sets an attribute ``TYPE_CHECKING``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in _NAME_SETTERS:
            return True
        if isinstance(node, ast.Attribute):
            if node.attr in _NAME_SETTERS or node.attr in _DUNDER_SETTERS:
                return True
            if node.attr == "TYPE_CHECKING" and not isinstance(node.ctx, ast.Load):
                return True
        if isinstance(node, ast.Constant) and node.value == "TYPE_CHECKING":
            return True
        if isinstance(node, ast.keyword) and node.arg == "TYPE_CHECKING":
            return True
        if isinstance(node, ast.Import | ast.ImportFrom):
            modules = (
                [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]
            )
            if "builtins" in modules:
                return True
    return False


def _type_checking_imports(tree: ast.AST) -> set[int]:
    """The ids of the import nodes only a type checker runs: in the body (never the ``else``) of
    ``if TYPE_CHECKING:`` (imported by ``from typing import TYPE_CHECKING``) or ``if
    typing.TYPE_CHECKING:`` (``import typing``). Nothing is skipped when the file binds the name
    or the module any other way, or when it can set a name it computes (``_can_set_names``): then
    the condition could be true when the code runs. A heuristic, like every ``HC-*`` rule: it
    catches the honest stub import, not a determined author."""
    if _can_set_names(tree):
        return set()
    plain: dict[str, bool] = {}
    for name, allowed in _bound_names(tree):
        plain[name] = plain.get(name, True) and allowed
    tests = {"TYPE_CHECKING"} if plain.get("TYPE_CHECKING") else set()
    tests.update(f"{m}.TYPE_CHECKING" for m in _TYPING_MODULES if plain.get(m))
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and _dotted(node.test) in tests:
            for branch in node.body:
                found.update(
                    id(inner)
                    for inner in ast.walk(branch)
                    if isinstance(inner, ast.Import | ast.ImportFrom)
                )
    return found


def _python_rules(path: str, tree: ast.AST, ctx: Context) -> list[Finding]:
    """``HC-PROC``, ``HC-NET``, ``HC-PANDAS`` and the built-in nudges, from the syntax tree of a
    file of the package (``src/``); tests may use what they like. ``HC-NET`` skips an import that
    only a type checker runs (``_type_checking_imports``)."""
    out: list[Finding] = []
    in_src = path.startswith("src/")
    typing_only = _type_checking_imports(tree) if in_src and ctx.type == "data" else set()
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        for module in modules:
            top = module.partition(".")[0]
            if not in_src:
                continue
            if ctx.type in ("execution", "data") and top in _PROC_MODULES:
                out.append(Finding(path, line, "HC-PROC", f"imports {module}."))
            net = module in _NET_MODULES or top in _NET_MODULES - {"urllib"}
            if ctx.type == "data" and net and id(node) not in typing_only:
                out.append(
                    Finding(path, line, "HC-NET",
                            f"imports {module}; read the network through self.http.")
                )  # fmt: skip
            if ctx.type == "data" and top == "pandas":
                out.append(
                    Finding(path, line, "HC-PANDAS",
                            "imports pandas; a source returns a polars DataFrame.")
                )  # fmt: skip
        if in_src and isinstance(node, ast.Call) and ctx.type in ("execution", "data"):
            name = _dotted(node.func)
            if name in _PROC_CALLS:
                out.append(Finding(path, node.lineno, "HC-PROC", f"calls {name}."))
        if in_src and isinstance(node, ast.ClassDef):
            out.extend(_builtin_nudges(path, node, ctx))
    return _dedupe(out)


def _builtin_nudges(path: str, node: ast.ClassDef, ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    for item in node.body:
        if not (isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant)):
            continue
        names = [t.id for t in item.targets if isinstance(t, ast.Name)]
        value = item.value.value
        if not isinstance(value, str):
            continue
        if ctx.type == "data" and "id" in names and value in ctx.core_sources:
            out.append(
                Finding(path, item.lineno, "W-BUILTIN-SOURCE",
                        f"the core has a source '{value}'; prefer it (vth data sources).")
            )  # fmt: skip
        if ctx.type == "execution" and "name" in names:
            parts = set(re.split(r"[-_.]", value))
            near = sorted(a for a in ctx.core_algos if a in parts and a != value)
            if near:
                out.append(
                    Finding(path, item.lineno, "W-BUILTIN-ALGO",
                            f"'{value}' is named like the core algorithm '{near[0]}'; prefer it "
                            "(vth exec algos).")
                )  # fmt: skip
    return out


def _dedupe(findings: list[Finding]) -> list[Finding]:
    return sorted(set(findings))


def _order_calls(path: str, lines: list[str]) -> list[Finding]:
    out = []
    for number, line in enumerate(lines, 1):
        for match in _JS_CALL.finditer(line):
            name = match.group(1)
            if name in _JS_SAFE_CALLS:
                continue
            low = name.lower()
            camel = re.search(r"[a-z0-9]Order", name) is not None
            if low.startswith(("submit", "cancel", "order")) or camel:
                out.append(
                    Finding(path, number, "HC-ORDER",
                            f"calls {name}(); a plugin is read only and sends no order.")
                )  # fmt: skip
    return out


def hardcode_findings(path: str, text: str, ctx: Context) -> list[Finding]:
    """The ``HC-*`` and ``W-BUILTIN-*`` findings of one text file of an entry; ``path`` is relative
    to the entry with ``/`` separators."""
    out: list[Finding] = []
    lines = text.splitlines()
    name = path.rsplit("/", 1)[-1]
    docs = _DOCS.fullmatch(name) is not None
    tests = _in_tests(path)
    for number, line in enumerate(lines, 1):
        for match in _HOME.finditer(line):
            out.append(
                Finding(path, number, "HC-PATH", f"holds the absolute path {match.group(0)}.")
            )
        for match in _MACHINE.finditer(line):
            out.append(Finding(path, number, "HC-HOST", f"names the machine {match.group(1)}."))
        for match in _BARE_PORT.finditer(line):
            host = match.group(1)
            if not (tests and host == "localhost") and not _MACHINE.fullmatch(host):
                out.append(
                    Finding(path, number, "HC-HOST", f"names the machine {host}:{match.group(2)}.")
                )
        if not tests:
            for match in (*_IPV4.finditer(line), *_IPV6.finditer(line)):
                if _private(match.group(1)):
                    out.append(
                        Finding(path, number, "HC-IP",
                                f"holds the private or loopback address {match.group(1)}.")
                    )  # fmt: skip
        if not docs:
            for match in _EMAIL.finditer(line):
                if not _EXAMPLE_DOMAIN.fullmatch(match.group(1)):
                    out.append(Finding(path, number, "HC-USER", "holds an e-mail address."))
            for match in _ENV_READ.finditer(line):
                variable = match.group(1) or match.group(2)
                if _SECRET_NAME.search(variable) and variable not in ctx.credentials:
                    out.append(
                        Finding(path, number, "HC-ENV",
                                f"reads {variable} from the environment; name it in [tool.vth] "
                                "credentials and take it from the core.")
                    )  # fmt: skip
    if not docs and ctx.type in ("execution", "data", "broker", "plugin"):
        out.extend(_url_findings(path, text, lines, ctx))
    if name.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree is not None:
            out.extend(_python_rules(path, tree, ctx))
            if ctx.type == "broker":
                from vector_trading.extensions.check_contract import own_client_findings

                out.extend(own_client_findings(path, tree))
    if ctx.type == "plugin" and name.endswith((".js", ".mjs", ".html", ".htm")):
        out.extend(_order_calls(path, lines))
    return _dedupe(out)


def _url_findings(path: str, text: str, lines: list[str], ctx: Context) -> list[Finding]:
    out: list[Finding] = []
    candidates: list[tuple[int, str, str | None, str]] = []
    if path.endswith(".py"):
        try:
            constants = _strings(ast.parse(text))
        except SyntaxError:
            constants = []
        for number, value in constants:
            for match in _URL.finditer(value):
                candidates.append((number, match.group(1).lower(), match.group(2), match.group(0)))
            if _HOST_LITERAL.fullmatch(value):
                candidates.append((number, value, None, value))
    else:
        for number, line in enumerate(lines, 1):
            for match in _URL.finditer(line):
                candidates.append((number, match.group(1).lower(), match.group(2), match.group(0)))
    for number, host, port, shown in candidates:
        if _machine(host) or (_BARE_PORT.search(shown) and "." not in host):
            continue
        if not _url_allowed(host, port, ctx, path):
            out.append(
                Finding(path, number, "HC-URL",
                        f"names {shown}, a host the manifest does not declare.")
            )  # fmt: skip
    return out


# ----------------------------------------------------------------------------- PY-ONLY

#: Build files of compiled code, by name: Rust, CMake, Meson, node-gyp and a setuptools script.
_BUILD_FILES: Final = frozenset(
    {"Cargo.toml", "Cargo.lock", "build.rs", "CMakeLists.txt", "meson.build", "binding.gyp",
     "setup.py"}
)  # fmt: skip
#: The first bytes of a native executable or library (ELF, Mach-O, Windows PE) and WebAssembly.
_BINARY_MAGIC: Final = (
    b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"MZ", b"\0asm"
)  # fmt: skip
#: ``[tool.*]`` tables of builders of compiled extensions.
_NATIVE_TOOLS: Final = ("maturin", "scikit-build", "cibuildwheel", "setuptools-rust")
_SETUPTOOLS_BACKEND: Final = "setuptools.build_meta"


def _table(document: dict[str, Any], key: str) -> dict[str, Any]:
    found = document.get(key)
    return found if isinstance(found, dict) else {}


def _pyproject_findings(path: str, text: str) -> list[Finding]:
    try:
        document: dict[str, Any] = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    out: list[Finding] = []
    tool = _table(document, "tool")
    vth = _table(tool, "vth")
    native = sorted(key for key in ("native", "languages") if key in vth)
    if native:
        out.append(Finding(path, 0, "PY-ONLY", f"[tool.vth] {', '.join(native)}: a package is "
                           "Python only; compiled code is not installed."))  # fmt: skip
    setuptools = _table(tool, "setuptools")
    if "ext-modules" in setuptools:
        out.append(Finding(path, 0, "PY-ONLY", "[tool.setuptools] ext-modules builds a compiled "
                           "extension; a package is Python only."))  # fmt: skip
    for name in sorted(set(tool) & set(_NATIVE_TOOLS)):
        out.append(Finding(path, 0, "PY-ONLY", f"[tool.{name}] builds compiled code; a package "
                           "is Python only."))  # fmt: skip
    system = document.get("build-system")
    backend = system.get("build-backend") if isinstance(system, dict) else None
    if backend is not None and backend != _SETUPTOOLS_BACKEND:
        out.append(Finding(path, 0, "PY-ONLY", f"build-backend {str(backend)[:60]!r}: a package "
                           f"builds with {_SETUPTOOLS_BACKEND} alone."))  # fmt: skip
    return out


def compiled_findings(files: Mapping[str, bytes]) -> list[Finding]:
    """``PY-ONLY``: every file of an entry (relative path to bytes) that is compiled code or builds
    it. A plugin is Python, or HTML and JS for a page: a native library, object or executable (by
    its suffix or its first bytes), a wheel or egg, WebAssembly, the source of a compiled language
    (``contracts.COMPILED_SUFFIXES``), a build file of one (``Cargo.toml``, ``CMakeLists.txt``,
    ``build.rs``, ``setup.py`` ...) and a ``pyproject.toml`` that declares ``native``, builds an
    extension or names a backend other than setuptools are refused. Nothing is run."""
    out: list[Finding] = []
    for path, data in sorted(files.items()):
        name = path.rsplit("/", 1)[-1]
        lower = name.lower()
        if name in _BUILD_FILES:
            out.append(Finding(path, 0, "PY-ONLY", "builds compiled code; a plugin is Python, or "
                               "HTML and JS for a page."))  # fmt: skip
        elif lower.endswith(COMPILED_SUFFIXES) or ".so." in lower:
            out.append(Finding(path, 0, "PY-ONLY", "is compiled code or its source; a plugin is "
                               "Python, or HTML and JS for a page."))  # fmt: skip
        elif data.startswith(_BINARY_MAGIC) and b"\0" in data[:4096]:
            out.append(Finding(path, 0, "PY-ONLY", "is a native binary; a plugin holds no "
                               "compiled code."))  # fmt: skip
        elif name == "pyproject.toml":
            out.extend(_pyproject_findings(path, data.decode("utf-8", errors="replace")))
    return out
