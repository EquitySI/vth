"""The rules of the community checker, written once (Spec 41 sections 6 and 17).

Every rule has an id, the step that runs it, its level (``fail`` exits 1, ``warn`` never fails a
build), the entry types it applies to and one line saying what it refuses. Every rule has a fixture
that breaks only it, ``check_fixtures/<rule id>/bad/``, and one that passes,
``check_fixtures/<rule id>/good/``; ``tests/python/test_check_rules.py`` fails a rule without them.
The module is pure: no disk, network, clock or environment.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from vector_trading.extensions.contracts import (
    PACKAGE_PLUGIN_KINDS,
    PLUGIN_KINDS,
    PluginKind,
    plugin_kind,
)

__all__ = [
    "CATALOG_KIND_OF",
    "COMMUNITY_TAG",
    "FORMS",
    "KIND_OF",
    "KIND_OF_FORM",
    "LEVELS",
    "PACKAGE_FORMS",
    "PACKAGE_TYPES",
    "PLACEHOLDER_MARK",
    "RULES",
    "STEPS",
    "TYPES",
    "Finding",
    "Form",
    "Rule",
    "Step",
    "Type",
    "form_of",
    "rule",
]

#: The type of an entry is its kind: one of the seven (``contracts.PLUGIN_KINDS``).
Type = PluginKind
#: The form of an entry, what the steps read: a page is ``plugin`` (``src/vth-plugin.json``), a
#: connector ``broker``, an execution package ``execution``, a chat harness ``harness``, a dataset
#: ``data`` (a Python package) or ``dataset`` (a recipe, ``src/dataset.json``), a market profile
#: ``profile`` (``src/profile.yaml``) and an execution profile ``execution-profile``
#: (``src/execution-profile.yaml``). The form is the base entry of a checker fixture
#: (``_base/<form>/``).
Form = Literal[
    "execution", "data", "broker", "plugin", "profile", "dataset", "harness", "execution-profile"
]
Step = Literal["entry", "manifest", "syntax", "contract", "hardcode", "secret"]
Level = Literal["fail", "warn"]

#: The entry types: the seven kinds.
TYPES: Final[tuple[Type, ...]] = PLUGIN_KINDS
#: The kinds whose entry is a Python package (``pyproject.toml`` and ``src/``).
PACKAGE_TYPES: Final[tuple[Type, ...]] = PACKAGE_PLUGIN_KINDS
FORMS: Final[tuple[Form, ...]] = (
    "execution", "data", "broker", "plugin", "profile", "dataset", "harness", "execution-profile",
)  # fmt: skip
#: The forms that are Python packages.
PACKAGE_FORMS: Final[tuple[Form, ...]] = ("execution", "data", "broker", "harness")
#: The steps in the order they run. ``--static`` skips ``contract``: no author code runs.
STEPS: Final[tuple[Step, ...]] = ("entry", "manifest", "syntax", "contract", "hardcode", "secret")
LEVELS: Final[tuple[Level, ...]] = ("fail", "warn")
#: The kind of each form.
KIND_OF_FORM: Final[dict[Form, PluginKind]] = {
    "execution": "execution",
    "data": "dataset",
    "broker": "connector",
    "plugin": "page",
    "profile": "profile",
    "dataset": "dataset",
    "harness": "harness",
    "execution-profile": "execution-profile",
}
#: The catalog kind of each form (``CatalogEntry.kind``: the kind an ``entry.json`` says).
CATALOG_KIND_OF: Final[dict[Form, str]] = {
    "execution": "execution",
    "data": "source",
    "broker": "connector",
    "plugin": "js",
    "profile": "profile",
    "dataset": "dataset",
    "harness": "harness",
    "execution-profile": "execution-profile",
}
#: The kind of each package form: what its ``[tool.vth] kind`` must say.
KIND_OF: Final[dict[str, PluginKind]] = {
    "execution": "execution",
    "data": "dataset",
    "broker": "connector",
    "harness": "harness",
}
_FORM_OF_KIND: Final[dict[PluginKind, Form]] = {
    "execution": "execution",
    "connector": "broker",
    "page": "plugin",
    "profile": "profile",
    "harness": "harness",
    "execution-profile": "execution-profile",
}


def form_of(name: str, *, package: bool) -> Form:
    """The form of an entry named by its kind (``dataset`` is ``data`` when the entry is a Python
    ``package`` and ``dataset``, a recipe, when not), by a former kind name (``source`` is a
    dataset package) or by its form. ``ConfigError`` for a name that is none of them."""
    if name == "dataset":
        return "data" if package else "dataset"
    if name in FORMS:
        return name
    kind = plugin_kind(name)
    return "data" if kind == "dataset" else _FORM_OF_KIND[kind]


#: The tag every entry that is not official carries in its listing (Spec 41 section 17).
COMMUNITY_TAG: Final = "vth-community"
#: The text the template's placeholder files hold (its images too): a file that holds it is not
#: real content yet, and the checker refuses it outside the ``_template`` folder.
PLACEHOLDER_MARK: Final = "vth-template-placeholder"

_ALL = TYPES
#: The kinds that may name an address in their code; a chat harness opens no connection.
_ADDRESSED: Final[tuple[Type, ...]] = ("connector", "dataset", "execution", "page")
_CODE: Final[tuple[Type, ...]] = (*_ADDRESSED, "harness")


@dataclass(frozen=True)
class Rule:
    """One rule: ``id`` (``AREA-NAME``), ``step``, ``level``, ``types`` (the kinds it applies
    to) and ``summary``."""

    id: str
    step: Step
    level: Level
    types: tuple[Type, ...]
    summary: str


@dataclass(frozen=True, order=True)
class Finding:
    """One finding: the rule, the file (relative to the entry, ``/`` separated), the line (0 when
    the finding is about the whole file or entry) and the message. A secret in a message is
    already redacted."""

    path: str
    line: int
    rule: str
    message: str

    def text(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{self.rule} {where} {self.message}"


def _r(id_: str, step: Step, types: tuple[Type, ...], summary: str, level: Level = "fail") -> Rule:
    return Rule(id_, step, level, types, summary)


#: Every rule, in the order the checker runs them.
RULES: Final[tuple[Rule, ...]] = (
    # (1) layout and entry.json
    _r(
        "ENT-FILE",
        "entry",
        _ALL,
        "README.md (or the version 1 entry.json, DESCRIPTION.txt, CHANGELOG.md) or the images "
        "break the entry template (entry.check_entry), the change log has no note for the version, "
        "or src/ of a market or an execution profile or of a recipe holds another file.",
    ),
    _r(
        "ENT-OWNER",
        "entry",
        _ALL,
        "the folder does not name a valid owner and name: <kind>/<owner>/<name>, or for a "
        "package also <owner>.<name>; a reserved owner is refused.",
    ),
    _r(
        "ENT-TAG",
        "entry",
        _ALL,
        "an entry whose owner is not the official one lacks the tag vth-community in its listing.",
    ),
    _r(
        "ENT-LICENSE",
        "entry",
        _ALL,
        "a community entry names the Proprietary license, which only official entries may use.",
    ),
    _r(
        "ENT-PLACEHOLDER",
        "entry",
        _ALL,
        "a file still holds the template's placeholder mark outside the _template folder.",
    ),
    _r(
        "ENT-VERSION-FOLDER",
        "entry",
        _ALL,
        "a folder of the entry, at any depth, is named like a version (1.0.1, v1.0.1): a version "
        "is a release, not a folder; the code is in src/ and the manifest states the version.",
    ),
    _r(
        "ENT-RELEASED",
        "entry",
        _ALL,
        "the version the manifest states is released and what an install writes (the files of "
        "src/, the build tables of pyproject.toml, the setup object, the requests) differs from "
        "that release: a released version never changes.",
    ),
    # (2) the manifest
    _r(
        "MAN-PARSE",
        "manifest",
        _ALL,
        "the manifest of the type is missing or the core's parser "
        "refuses it (pyproject.toml, src/vth-plugin.json, src/profile.yaml, src/dataset.json, "
        "src/execution-profile.yaml), or it states no version.",
    ),
    _r(
        "MAN-KIND",
        "manifest",
        PACKAGE_TYPES,
        "[tool.vth] kind is not the entry's kind (connector, dataset, execution or harness; the "
        "former source is a dataset).",
    ),
    _r(
        "MAN-ADJUSTED",
        "manifest",
        ("dataset",),
        "a dataset package does not declare adjusted = true or false in [tool.vth].",
    ),
    _r(
        "MAN-NAME",
        "manifest",
        PACKAGE_TYPES,
        "[project].name is not the id, or the package is not "
        "in src/vth/community_<owner>/<slug>/ as an implicit namespace package.",
    ),
    _r(
        "MAN-ENTRYPOINT",
        "manifest",
        PACKAGE_TYPES,
        "no entry point in the group of the kind, or one outside the package's import path.",
    ),
    _r(
        "PY-ONLY",
        "manifest",
        _ALL,
        "the entry holds compiled code: a native library or object (.so, .pyd, .dll, .dylib, "
        "a binary file), a wheel, WebAssembly, the source or build file of a compiled language "
        "(Rust, C, C++, Cython, Go; Cargo.toml, CMakeLists.txt, build.rs, setup.py), or a "
        "pyproject.toml that builds an extension (native, ext-modules, a backend other than "
        "setuptools). A plugin is Python, or HTML and JS for a page.",
    ),
    # (3) syntax
    _r("SYN-PYTHON", "syntax", _CODE, "a .py file does not parse."),
    _r("SYN-JSON", "syntax", _ALL, "a .json file does not parse."),
    _r("SYN-YAML", "syntax", _ALL, "a .yaml or .yml file does not parse."),
    _r("SYN-JS", "syntax", ("page",), "node --check refuses a .js file."),
    _r(
        "SYN-HTML",
        "syntax",
        ("page",),
        "an HTML file has an inline script or loads a file from a URL.",
    ),
    _r(
        "SYN-LINT",
        "syntax",
        ("execution", "harness"),
        "the execution lint (lint_algo) refuses a file: no I/O, clock, randomness or network in "
        "an algorithm; or the lint of a chat harness (lint_harness) does: it only declares and "
        "translates, and starts, opens and reads nothing.",
    ),
    _r(
        "JS-API",
        "syntax",
        ("page",),
        "the plugin calls a host API namespace its permissions do not open.",
    ),
    _r(
        "JS-NET",
        "syntax",
        ("page",),
        "the plugin uses fetch, WebSocket, XMLHttpRequest, "
        "EventSource, sendBeacon, import() or window.open with an empty connect (a worker "
        "plugin's network calls are HC-NET's).",
    ),
    # (4) the input to output contract, offline (runs author code; skipped by --static)
    _r("CON-SOURCE", "contract", ("dataset",), "check_source refuses the source class."),
    _r(
        "CON-FRAME",
        "contract",
        ("dataset",),
        "load on the fixture transport does not return the "
        "DataFrame contract (testing.check_frame), or there is no fixture.",
    ),
    _r(
        "CON-STREAM",
        "contract",
        ("dataset",),
        "a source with streams = True records no stream in its fixture, or the recorded updates, "
        "replayed through append_bars into a temporary dataset of the fixture load, are refused, "
        "write no row or leave a dataset that breaks the DataFrame contract.",
    ),
    _r(
        "CON-POLL",
        "contract",
        ("dataset",),
        "a dataset package whose modes hold realtime polls its vendor (streams = False) but its "
        "poll_seconds(interval) gives no number of seconds from 15 to 300 for an interval of its "
        "markets, or the modes of its manifest and of its source class differ.",
    ),
    _r("CON-ALGO", "contract", ("execution",), "check_algo refuses the algorithm."),
    _r("CON-CONNECTOR", "contract", ("connector",), "check_connector refuses the connector class."),
    _r(
        "CON-HARNESS",
        "contract",
        ("harness",),
        "check_harness refuses the harness class or an answer of it differs from the saved one "
        "(tests/harness_answers.json), a rule of the package is broken or not shown "
        "(PKG-HAR-R1 to PKG-HAR-R3), or the package does not ship its pyproject.toml.",
    ),
    _r(
        "CON-PROFILE",
        "contract",
        ("profile",),
        "the core's profile loader refuses profile.yaml or "
        "its calendar has no trading day in a week.",
    ),
    _r(
        "CON-DATASET",
        "contract",
        ("dataset",),
        "a request of dataset.json is refused by its source or plans no chunk, offline.",
    ),
    _r(
        "CON-PLUGIN",
        "contract",
        ("page",),
        "a plugin never calls vth.ui.setStatus, or calls it with a string or a state "
        "other than running or disconnected (the community mock host reports its run here too); "
        "a worker plugin does not start in the worker mock host, draws no view within 2 s, calls "
        "a host method its permissions do not open, or leaves a view.event unanswered.",
    ),
    _r(
        "HC-VIEW",
        "contract",
        ("page",),
        "a worker plugin calls vth.view.render, in the worker mock host, with a tree that "
        "vth.view.v1 refuses: an unknown component, prop or key, a URL-bearing key, a cap.",
    ),
    # (5) hard-coded environment values
    _r(
        "HC-PATH",
        "hardcode",
        _ALL,
        "an absolute path of a person or a machine (/home/<x>, "
        "/Users/<x>, /root, C:\\Users\\<x>, /mnt/, /tmp/<name>).",
    ),
    _r(
        "HC-HOST",
        "hardcode",
        _ALL,
        "a machine name (*.local, *.lan, *.internal, *.corp, a bare host name with a port).",
    ),
    _r("HC-IP", "hardcode", _ALL, "a private, loopback or link-local IP address outside tests/."),
    _r(
        "HC-URL",
        "hardcode",
        _ADDRESSED,
        "a URL or host literal that the manifest's hosts, origins or connect does not name.",
    ),
    _r(
        "HC-ENV",
        "hardcode",
        _CODE,
        "a read of an environment variable named like a key, token, "
        "secret or password that [tool.vth] credentials does not name.",
    ),
    _r(
        "HC-USER",
        "hardcode",
        _ALL,
        "an e-mail address outside the authors of pyproject.toml and LICENSE.",
    ),
    _r(
        "HC-PROC",
        "hardcode",
        ("execution", "dataset"),
        "subprocess, os.system, eval, exec, pickle.loads or socket in the package.",
    ),
    _r(
        "HC-NET",
        "hardcode",
        ("dataset", "page"),
        "a direct HTTP or WebSocket client (requests, urllib.request, httpx, aiohttp, "
        "websockets): a source reads the network through self.http and open_socket; a worker "
        "plugin uses importScripts, import(, new Worker, SharedWorker or sendBeacon, or fetch, "
        "XMLHttpRequest, WebSocket or EventSource with an empty connect.",
    ),
    _r(
        "HC-PANDAS",
        "hardcode",
        ("dataset",),
        "the source imports pandas: the data contract is a polars DataFrame.",
    ),
    _r(
        "HC-ORDER",
        "hardcode",
        ("page",),
        "a plugin calls submit, cancel or an order function: plugins are read only.",
    ),
    _r(
        "HC-WORKER-DOM",
        "hardcode",
        ("page",),
        "a worker plugin names document, window, localStorage, location. or innerHTML, which a "
        "worker does not have: it draws through vth.view.",
    ),
    _r(
        "HC-WORKER-BUNDLE",
        "hardcode",
        ("page",),
        "a worker plugin is not one classic script: its entry is over 1 MB or has an import or "
        "export statement, or src/ holds another script, page or style file.",
    ),
    _r(
        "HC-WORKER-BROKER",
        "hardcode",
        ("page",),
        "a worker plugin of an owner other than the official one holds broker.read, which stays "
        "with the official owner (Spec 41 section 8.7).",
    ),
    _r(
        "HC-IFRAME-READ",
        "hardcode",
        ("page",),
        "an iframe plugin of an owner other than the official one lists system.read, usage.read "
        "or broker.read, which the host serves to such a plugin only as a worker (broker.read: to "
        "the official owner only; Spec 41 sections 8.6 and 8.7).",
    ),
    _r(
        "W-BUILTIN-SOURCE",
        "hardcode",
        ("dataset",),
        "the source has the id or the hosts of a core source; prefer the built-in.",
        "warn",
    ),
    _r(
        "W-BUILTIN-ALGO",
        "hardcode",
        ("execution",),
        "the algorithm is named like a core one; prefer the built-in.",
        "warn",
    ),
    _r(
        "CON-OWN-CLIENT",
        "hardcode",
        ("connector",),
        "a connector package creates its own HTTP client, socket, thread or process, uses "
        "requests, urllib.request, subprocess or ctypes, imports a private name of the core, or a "
        "file of it imports testing.py or a test_*.py: a connector sends every request on the "
        "client the core gives it (testing.py and test_*.py themselves are not read).",
    ),
    # (6) secrets
    _r(
        "SEC-FILE",
        "secret",
        _ALL,
        "a secret file: .env, .env.*, *.pem, *.key, *.p12, *.pfx, "
        "id_rsa*, id_ed25519*, .netrc, .git-credentials, credentials*.json, *.kdbx, an .npmrc with "
        "_authToken.",
    ),
    _r(
        "SEC-PATTERN",
        "secret",
        _ALL,
        "a key or token pattern (AWS, GitHub, Slack, Google, Stripe, "
        "sk-, a private key, a JWT, an Authorization header).",
    ),
    _r("SEC-URL", "secret", _ALL, "a password in a URL, or a key, token or password in its query."),
    _r(
        "SEC-ASSIGN",
        "secret",
        _ALL,
        "a key, secret, token, password or private key assigned a literal of 8 or more characters.",
    ),
    _r(
        "SEC-ENTROPY",
        "secret",
        _ALL,
        "a string literal of 24 or more base64 or hex characters "
        "with an entropy of 4.2 bits per character or more.",
    ),
    _r(
        "SEC-HISTORY",
        "secret",
        _ALL,
        "a secret rule matches a line added by a commit since the "
        "base, even when a later commit removed it.",
    ),
)

_BY_ID: Final = {item.id: item for item in RULES}


def rule(rule_id: str) -> Rule:
    """The rule of ``rule_id``; ``KeyError`` for an id that is not one."""
    return _BY_ID[rule_id]
