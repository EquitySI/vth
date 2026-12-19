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

from vector_trading.extensions.contracts import Kind

__all__ = [
    "CATALOG_KIND_OF",
    "COMMUNITY_TAG",
    "KIND_OF",
    "LEVELS",
    "PACKAGE_TYPES",
    "PLACEHOLDER_MARK",
    "RULES",
    "STEPS",
    "TYPES",
    "Finding",
    "Rule",
    "Step",
    "Type",
    "rule",
]

Type = Literal["execution", "data", "broker", "plugin", "profile", "dataset"]
Step = Literal["entry", "manifest", "syntax", "contract", "hardcode", "secret"]
Level = Literal["fail", "warn"]

#: The entry types, in the order of Spec 41 section 17: three package kinds and three copy kinds.
TYPES: Final[tuple[Type, ...]] = ("execution", "data", "broker", "plugin", "profile", "dataset")
#: The types that are Python packages (``pyproject.toml`` and ``src/``).
PACKAGE_TYPES: Final[tuple[Type, ...]] = ("execution", "data", "broker")
#: The steps in the order they run. ``--static`` skips ``contract``: no author code runs.
STEPS: Final[tuple[Step, ...]] = ("entry", "manifest", "syntax", "contract", "hardcode", "secret")
LEVELS: Final[tuple[Level, ...]] = ("fail", "warn")
#: The catalog kind of each entry type.
CATALOG_KIND_OF: Final = {
    "execution": "execution",
    "data": "source",
    "broker": "connector",
    "plugin": "js",
    "profile": "profile",
    "dataset": "dataset",
}
#: The extension kind of each package type.
KIND_OF: Final[dict[str, Kind]] = {
    "execution": "execution",
    "data": "source",
    "broker": "connector",
}
#: The tag every entry that is not official carries in ``entry.json`` (Spec 41 section 17).
COMMUNITY_TAG: Final = "vth-community"
#: The text the template's placeholder files hold (its images too): a file that holds it is not
#: real content yet, and the checker refuses it outside the ``_template`` folder.
PLACEHOLDER_MARK: Final = "vth-template-placeholder"

_ALL = TYPES
_CODE: Final[tuple[Type, ...]] = ("execution", "data", "broker", "plugin")


@dataclass(frozen=True)
class Rule:
    """One rule: ``id`` (``AREA-NAME``), ``step``, ``level``, ``types`` and ``summary``."""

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
        "entry.json, DESCRIPTION.txt, CHANGELOG.md or the images break "
        "the entry template (entry.check_entry).",
    ),
    _r(
        "ENT-OWNER",
        "entry",
        _ALL,
        "the folder does not name a valid owner and name: "
        "<owner>.<slug> for a package, <owner>/<name> for a copy kind; a reserved owner is "
        "refused.",
    ),
    _r(
        "ENT-TAG",
        "entry",
        _ALL,
        "an entry whose owner is not the official one lacks the tag vth-community in entry.json.",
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
    # (2) the manifest
    _r(
        "MAN-PARSE",
        "manifest",
        _ALL,
        "the manifest of the type is missing or the core's parser "
        "refuses it ([tool.vth], vth-plugin.json, profile.yaml, dataset.json).",
    ),
    _r(
        "MAN-KIND",
        "manifest",
        PACKAGE_TYPES,
        "[tool.vth] kind is not the kind of the type "
        "(data: source, execution: execution, broker: connector).",
    ),
    _r(
        "MAN-ADJUSTED",
        "manifest",
        ("data",),
        "a data source does not declare adjusted = true or false in [tool.vth].",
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
        "NAT-LOCK",
        "manifest",
        PACKAGE_TYPES,
        "a native crate (Cargo.toml) has no Cargo.lock in its folder or above it.",
    ),
    _r(
        "NAT-DEPS",
        "manifest",
        PACKAGE_TYPES,
        "a crate dependency is not from crates.io: a git, registry or outside path dependency, a "
        "[patch] or [replace], a non crates.io source in Cargo.lock, or a .cargo/config.",
    ),
    # (3) syntax
    _r("SYN-PYTHON", "syntax", _CODE, "a .py file does not parse."),
    _r("SYN-JSON", "syntax", _ALL, "a .json file does not parse."),
    _r("SYN-YAML", "syntax", _ALL, "a .yaml or .yml file does not parse."),
    _r("SYN-JS", "syntax", ("plugin",), "node --check refuses a .js file."),
    _r(
        "SYN-HTML",
        "syntax",
        ("plugin",),
        "an HTML file has an inline script or loads a file from a URL.",
    ),
    _r(
        "SYN-LINT",
        "syntax",
        ("execution",),
        "the execution lint (lint_algo) refuses a file: no "
        "I/O, clock, randomness or network in an algorithm.",
    ),
    _r(
        "JS-API",
        "syntax",
        ("plugin",),
        "the plugin calls a host API namespace its permissions do not open.",
    ),
    _r(
        "JS-NET",
        "syntax",
        ("plugin",),
        "the plugin uses fetch, WebSocket, XMLHttpRequest, "
        "EventSource, sendBeacon, import() or window.open with an empty connect (a worker "
        "plugin's network calls are HC-NET's).",
    ),
    # (4) the input to output contract, offline (runs author code; skipped by --static)
    _r("CON-SOURCE", "contract", ("data",), "check_source refuses the source class."),
    _r(
        "CON-FRAME",
        "contract",
        ("data",),
        "load on the fixture transport does not return the "
        "DataFrame contract (testing.check_frame), or there is no fixture.",
    ),
    _r(
        "CON-STREAM",
        "contract",
        ("data",),
        "a source with streams = True records no stream in its fixture, or the recorded updates, "
        "replayed through append_bars into a temporary dataset of the fixture load, are refused, "
        "write no row or leave a dataset that breaks the DataFrame contract.",
    ),
    _r("CON-ALGO", "contract", ("execution",), "check_algo refuses the algorithm."),
    _r("CON-CONNECTOR", "contract", ("broker",), "check_connector refuses the connector class."),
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
        ("plugin",),
        "a plugin version never calls vth.ui.setStatus, or calls it with a string or a state "
        "other than running or disconnected (the community mock host reports its run here too); "
        "a worker plugin does not start in the worker mock host, draws no view within 2 s, calls "
        "a host method its permissions do not open, or leaves a view.event unanswered.",
    ),
    _r(
        "HC-VIEW",
        "contract",
        ("plugin",),
        "a worker plugin calls vth.view.render, in the worker mock host, with a tree that "
        "vth.view.v1 refuses: an unknown component, prop or key, a URL-bearing key, a cap.",
    ),
    _r(
        "NAT-BUILD",
        "contract",
        PACKAGE_TYPES,
        "native code fails cargo check, cargo clippy -- -D warnings or cargo test (Rust), or the "
        "CMake build or ctest (C++), offline.",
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
        _CODE,
        "a URL or host literal that the manifest's hosts or connect does not name.",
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
        ("execution", "data"),
        "subprocess, os.system, eval, exec, pickle.loads or socket in the package.",
    ),
    _r(
        "HC-NET",
        "hardcode",
        ("data", "plugin"),
        "a direct HTTP client (requests, urllib.request, httpx, "
        "aiohttp): a source reads the network through self.http; a worker plugin uses "
        "importScripts, import(, new Worker, SharedWorker or sendBeacon, or fetch, "
        "XMLHttpRequest, WebSocket or EventSource with an empty connect.",
    ),
    _r(
        "HC-PANDAS",
        "hardcode",
        ("data",),
        "the source imports pandas: the data contract is a polars DataFrame.",
    ),
    _r(
        "HC-ORDER",
        "hardcode",
        ("plugin",),
        "a plugin calls submit, cancel or an order function: plugins are read only.",
    ),
    _r(
        "HC-WORKER-DOM",
        "hardcode",
        ("plugin",),
        "a worker plugin names document, window, localStorage, location. or innerHTML, which a "
        "worker does not have: it draws through vth.view.",
    ),
    _r(
        "HC-WORKER-BUNDLE",
        "hardcode",
        ("plugin",),
        "a worker plugin is not one classic script: its entry is over 1 MB or has an import or "
        "export statement, or its version folder holds another script, page or style file.",
    ),
    _r(
        "HC-WORKER-BROKER",
        "hardcode",
        ("plugin",),
        "a worker plugin of an owner other than the official one holds broker.read, which stays "
        "with the official owner (Spec 41 section 8.7).",
    ),
    _r(
        "HC-IFRAME-READ",
        "hardcode",
        ("plugin",),
        "an iframe plugin of an owner other than the official one lists system.read, usage.read "
        "or broker.read, which the host serves to such a plugin only as a worker (broker.read: to "
        "the official owner only; Spec 41 sections 8.6 and 8.7).",
    ),
    _r(
        "HC-BUILDNET",
        "hardcode",
        PACKAGE_TYPES,
        "a build script or CMake file reaches the network (build.rs with a socket, HTTP crate or "
        "download tool; FetchContent, ExternalProject_Add, file(DOWNLOAD), curl, wget).",
    ),
    _r(
        "HC-NATIVE-NET",
        "hardcode",
        PACKAGE_TYPES,
        "native code opens sockets (std::net, reqwest, socket(), curl_easy) in an entry that is "
        "not a data source or broker with non-empty hosts.",
    ),
    _r(
        "W-BUILTIN-SOURCE",
        "hardcode",
        ("data",),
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
