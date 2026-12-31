"""The two manifests (Spec 41 sections 5 and 8).

``PackageManifest`` is the ``[tool.vth]`` table of a Python package's own ``pyproject.toml``;
``JsPluginManifest`` is the ``vth-plugin.json`` of a JS plugin. Both parsers read text, touch no
disk or network, and raise ``ConfigError`` naming the field and the rule. The JSON Schema of the
JS manifest and of the host API is ``vth-plugin.schema.json`` in this folder.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final, cast

from vector_trading.errors import ConfigError
from vector_trading.extensions.contracts import (
    GROUP_OF_KIND,
    PACKAGE_PLUGIN_KINDS,
    PluginKind,
    supported_revisions,
)
from vector_trading.extensions.harness_manifest import HarnessManifest, parse_harness_table
from vector_trading.services.sources.base import MODES

__all__ = [
    "HOST_API_VERSION",
    "HOST_API_VERSIONS",
    "JS_BROKER_PERMISSIONS",
    "JS_LOCAL_PERMISSIONS",
    "JS_MARKET_PERMISSIONS",
    "JS_PERMISSIONS",
    "JS_PLUGIN_SCHEMA",
    "JS_RUNTIMES",
    "WORKER_ENTRY_MAX_BYTES",
    "WORKER_HOST_API",
    "JsPluginManifest",
    "PackageManifest",
    "load_plugin_schema",
    "parse_js_manifest",
    "parse_package_manifest",
    "ships_manifest",
]

#: The host API versions an ``iframe`` plugin may name in ``host_api`` (Spec 41 section 8.1).
HOST_API_VERSIONS: Final = (1, 2, 3)
#: The newest host API version of an ``iframe`` plugin: the connected account, read only (8.7).
HOST_API_VERSION: Final = HOST_API_VERSIONS[-1]
#: The host API of a ``worker`` plugin, and only of one: 1, 2 and 3 plus the view (section 8.8).
WORKER_HOST_API: Final = 4
#: ``runtime``: ``iframe`` (the default, a page in a sandboxed frame) or ``worker`` (one script in a
#: worker with no document, drawn by the host from ``vth.view.v1``; Spec 41 section 8.8).
JS_RUNTIMES: Final = ("iframe", "worker")
#: The entry of a ``worker`` plugin is one classic script of at most this many bytes.
WORKER_ENTRY_MAX_BYTES: Final = 1_000_000
#: The wire protocol of the host API (Spec 41 section 8.4).
JS_PLUGIN_SCHEMA: Final = "vth.plugin.v1"
#: The permission of host API 1.
JS_MARKET_PERMISSIONS: Final = frozenset({"market.read"})
#: The permissions that open local data (host API 2). A plugin that holds one has an empty
#: ``connect``, so what it reads cannot leave the browser (Spec 41 section 8.6).
JS_LOCAL_PERMISSIONS: Final = frozenset({"system.read", "usage.read"})
#: The permission of host API 3: the state of a connected broker account, read only. A plugin that
#: holds it has an empty ``connect`` too, so the account cannot leave the browser (section 8.7).
JS_BROKER_PERMISSIONS: Final = frozenset({"broker.read"})
#: Every permission a manifest may name.
JS_PERMISSIONS: Final = JS_MARKET_PERMISSIONS | JS_LOCAL_PERMISSIONS | JS_BROKER_PERMISSIONS

_HOST = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::[0-9]{1,5})?"
)
_MODE = re.compile("|".join(MODES))
_FIELD = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_VERSION = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:[-+][0-9A-Za-z.-]{1,32})?")
_ICON = re.compile(r"[a-z0-9-]{1,32}")
_ORIGIN = re.compile(
    r"(?:wss|https)://(?P<host>[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*)(?::(?P<port>[0-9]{1,5}))?"
)
_HTTPS_ORIGIN = re.compile(r"https://[a-z0-9.:-]+")
_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")

_TOOL_KEYS = frozenset(
    {
        "kind", "contract_revision", "hosts", "origins", "sends", "credentials", "adjusted",
        "modes", "harness",
    }
)  # fmt: skip
#: Keys of the compiled-code packages this core no longer installs: refused by name.
_NATIVE_KEYS = ("native", "languages")
_JS_KEYS = frozenset(
    {
        "schema",
        "name",
        "title",
        "version",
        "entry",
        "icon",
        "host_api",
        "runtime",
        "permissions",
        "connect",
        "sends",
    }
)
_MAX_LIST = 32
_MAX_SENDS = 300


def _reject(where: str, message: str) -> ConfigError:
    return ConfigError(f"{where}: {message}")


def _text(where: str, value: Any, key: str, *, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _reject(where, f"{key} must be a non-empty string.")
    if len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise _reject(where, f"{key} must be one line of at most {limit} characters.")
    return value.strip()


def _strings(where: str, value: Any, key: str, pattern: re.Pattern[str]) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > _MAX_LIST:
        raise _reject(where, f"{key} must be a list of at most {_MAX_LIST} strings.")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not pattern.fullmatch(item):
            raise _reject(where, f"{key} holds {item!r}, which is not allowed ({pattern.pattern}).")
        out.append(item)
    if len(set(out)) != len(out):
        raise _reject(where, f"{key} repeats an entry.")
    return tuple(out)


@dataclass(frozen=True)
class PackageManifest:
    """``[tool.vth]`` of a Python package: what the package is and what it may reach.

    ``kind`` is ``connector``, ``dataset``, ``execution`` or ``harness`` (a package that still
    writes the former ``source`` reads as ``dataset``); ``group`` is its entry-point group.
    ``hosts`` is a declaration the person reviews, not a wall (Spec 41 section 5.2). ``origins`` are
    the addresses a dataset sends in an ``Origin`` header and never contacts. ``adjusted`` and
    ``modes`` are ``None`` when a dataset does not declare them; ``harness`` is
    ``[tool.vth.harness]``, for a harness only. ``to_dict`` writes these four only when declared."""

    kind: PluginKind
    contract_revision: int
    hosts: tuple[str, ...]
    sends: str
    credentials: tuple[str, ...]
    adjusted: bool | None = None
    modes: tuple[str, ...] | None = None
    origins: tuple[str, ...] = ()
    harness: HarnessManifest | None = None

    @property
    def group(self) -> str:
        """The entry-point group of the package's kind."""
        return GROUP_OF_KIND[self.kind]

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": self.kind,
            "contract_revision": self.contract_revision,
            "hosts": list(self.hosts),
            "sends": self.sends,
            "credentials": list(self.credentials),
        }
        if self.adjusted is not None:
            out["adjusted"] = self.adjusted
        if self.modes is not None:
            out["modes"] = list(self.modes)
        if self.origins:
            out["origins"] = list(self.origins)
        if self.harness is not None:
            out["harness"] = self.harness.to_dict()
        return out


def _harness(where: str, table: dict[str, Any], kind: PluginKind) -> HarnessManifest | None:
    """``[tool.vth.harness]`` of a harness package, which must have one."""
    if kind == "harness":
        return parse_harness_table(table.get("harness"))
    if "harness" in table:
        raise _reject(where, "harness is a table of a harness package only.")
    return None


def _modes(where: str, table: dict[str, Any], kind: PluginKind) -> tuple[str, ...] | None:
    """``modes`` of a dataset package: ``offline``, which every dataset has because it loads its
    history, and ``realtime`` when its source is pushed or polled; ``None`` when not declared."""
    if "modes" not in table:
        return None
    if kind != "dataset":
        raise _reject(where, "modes is a field of a dataset package only.")
    found = _strings(where, table["modes"], "modes", _MODE)
    if "offline" not in found:
        raise _reject(where, "modes must hold offline: every dataset package loads its history.")
    return found


def _origins(where: str, table: dict[str, Any], kind: PluginKind) -> tuple[str, ...]:
    """``origins`` of a dataset package: ``https`` addresses with no path."""
    if "origins" not in table:
        return ()
    if kind != "dataset":
        raise _reject(where, "origins is a field of a dataset package only.")
    found = _strings(where, table["origins"], "origins", _HTTPS_ORIGIN)
    for origin in found:
        _origin(where, origin, "origins")
    return found


def _package_kind(where: str, kind: Any) -> PluginKind:
    """The kind of ``[tool.vth] kind``: one of the package kinds, or ``source`` read as
    ``dataset`` so that a package released before the kinds of today still installs."""
    if kind == "source":
        return "dataset"
    if kind not in PACKAGE_PLUGIN_KINDS:
        raise _reject(
            where, f"kind must be one of {', '.join(PACKAGE_PLUGIN_KINDS)}; found {kind!r}."
        )
    return cast(PluginKind, kind)


def parse_package_manifest(pyproject: str) -> PackageManifest:
    """The ``[tool.vth]`` table of a ``pyproject.toml`` text.

    Rules (Spec 41 section 5.1): unknown keys are refused, and ``native`` and ``languages`` by
    name (a package is Python only); ``kind`` is ``connector``, ``dataset``, ``execution`` or
    ``harness`` (``source`` reads as ``dataset``); ``contract_revision`` is an integer this core
    supports for that kind; ``hosts`` are lower-case host names (``dataset`` and ``connector`` name
    at least one, ``execution`` and ``harness`` none); ``sends`` is one line saying what data leaves
    (required for all but ``execution``); ``credentials`` are upper-case field names
    (``execution`` and ``harness`` have none); ``harness`` is the table of a ``harness`` and of no
    other kind (``harness_manifest``); ``modes`` (a ``dataset`` only, optional) holds
    ``offline`` and may hold ``realtime``;
    ``origins`` (a ``dataset`` only, optional) are ``https`` addresses without a path."""
    where = "pyproject.toml [tool.vth]"
    try:
        document = tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError as exc:
        raise _reject("pyproject.toml", f"is not valid TOML ({exc}).") from exc
    tool = document.get("tool")
    table = tool.get("vth") if isinstance(tool, dict) else None
    if not isinstance(table, dict):
        raise _reject(where, "the table is missing; add [tool.vth] with kind, contract_revision.")
    native = [key for key in _NATIVE_KEYS if key in table]
    if native:
        raise _reject(
            where,
            f"{', '.join(native)}: compiled code is not installed; a package is Python only. "
            "Remove the key and ship the package as Python.",
        )
    extra = sorted(set(table) - _TOOL_KEYS)
    if extra:
        raise _reject(
            where, f"unknown key {', '.join(extra)}; known: {', '.join(sorted(_TOOL_KEYS))}."
        )
    kind = _package_kind(where, table.get("kind"))
    revision = table.get("contract_revision")
    if not isinstance(revision, int) or isinstance(revision, bool):
        raise _reject(where, "contract_revision must be an integer.")
    low, high = supported_revisions(kind)
    if not low <= revision <= high:
        raise _reject(
            where,
            f"declares contract_revision {revision}, but this core implements "
            f"{high if low == high else f'{low} to {high}'} for {kind}.",
        )
    hosts = _strings(where, table.get("hosts", []), "hosts", _HOST)
    adjusted = table.get("adjusted")
    if adjusted is not None and not isinstance(adjusted, bool):
        raise _reject(where, "adjusted must be true or false.")
    if adjusted is not None and kind != "dataset":
        raise _reject(where, "adjusted is a field of a dataset package only.")
    credentials = _strings(where, table.get("credentials", []), "credentials", _FIELD)
    if kind == "execution":
        if hosts:
            raise _reject(where, "an execution package has no network access: hosts must be empty.")
        if credentials:
            raise _reject(where, "an execution package takes no credentials.")
        sends = _text(where, table.get("sends", "Nothing."), "sends", limit=_MAX_SENDS)
    else:
        if kind == "harness":
            if hosts:
                raise _reject(
                    where,
                    "a harness package opens no connection of its own: hosts must be empty; say "
                    "in sends what the program sends, and to whom.",
                )
            if credentials:
                raise _reject(where, "a harness package takes no credentials.")
        elif not hosts:
            raise _reject(where, f"a {kind} package names at least one host in hosts.")
        if "sends" not in table:
            raise _reject(where, "sends is required: one sentence saying what data leaves.")
        sends = _text(where, table["sends"], "sends", limit=_MAX_SENDS)
    modes = _modes(where, table, kind)
    origins = _origins(where, table, kind)
    harness = _harness(where, table, kind)
    return PackageManifest(
        kind, revision, hosts, sends, credentials, adjusted, modes, origins, harness
    )


def ships_manifest(pyproject: str) -> bool:
    """Whether the package of a ``pyproject.toml`` that parses installs that file with its metadata:
    ``license-files`` of ``[project]`` or of ``[tool.setuptools]`` names it. Without it an installed
    package has no ``[tool.vth]`` table to read (Spec 41 section 5.1)."""
    document = tomllib.loads(pyproject)
    tool = document.get("tool", {})
    tables = (document.get("project"), tool.get("setuptools") if isinstance(tool, dict) else None)
    lists = [table.get("license-files") for table in tables if isinstance(table, dict)]
    return any(isinstance(names, list) and "pyproject.toml" in names for names in lists)


@dataclass(frozen=True)
class JsPluginManifest:
    """``vth-plugin.json`` of a JS plugin (schema ``vth.plugin.v1``).

    ``runtime`` is ``iframe`` unless the manifest says ``worker``; ``to_dict`` writes it only for a
    worker plugin, so the document of an iframe plugin is the one it was before the field."""

    name: str
    title: str
    version: str
    entry: str
    icon: str
    host_api: int
    permissions: tuple[str, ...]
    connect: tuple[str, ...]
    sends: str
    runtime: str = "iframe"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": JS_PLUGIN_SCHEMA,
            "name": self.name,
            "title": self.title,
            "version": self.version,
            "entry": self.entry,
            "icon": self.icon,
            "host_api": self.host_api,
        }
        if self.runtime != "iframe":
            out["runtime"] = self.runtime
        out.update(
            {
                "permissions": list(self.permissions),
                "connect": list(self.connect),
                "sends": self.sends,
            }
        )
        return out


def _origin(where: str, value: Any, key: str = "connect") -> str:
    match = _ORIGIN.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise _reject(
            where,
            f"{key} holds {value!r}; use an exact origin such as wss://host or https://host "
            "(no wildcard, no path, no http: or ws:).",
        )
    port = match.group("port")
    if port is not None and not 0 < int(port) < 65536:
        raise _reject(where, f"{key} holds {value!r} with a port outside 1 to 65535.")
    return cast(str, value)


def parse_js_manifest(text: str) -> JsPluginManifest:
    """The manifest of a JS plugin from its ``vth-plugin.json`` text (Spec 41 section 8.1)."""
    where = "vth-plugin.json"
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise _reject(where, f"is not valid JSON ({exc}).") from exc
    if not isinstance(document, dict):
        raise _reject(where, "must be a JSON object.")
    extra = sorted(set(document) - _JS_KEYS)
    if extra:
        raise _reject(
            where, f"unknown key {', '.join(extra)}; known: {', '.join(sorted(_JS_KEYS))}."
        )
    missing = [
        k
        for k in ("schema", "name", "title", "version", "entry", "host_api", "sends")
        if k not in document
    ]
    if missing:
        raise _reject(where, f"missing {', '.join(missing)}.")
    if document["schema"] != JS_PLUGIN_SCHEMA:
        raise _reject(where, f"schema must be {JS_PLUGIN_SCHEMA!r}; found {document['schema']!r}.")
    name = document["name"]
    if not isinstance(name, str) or not _NAME.fullmatch(name) or len(name) > 48:
        raise _reject(
            where,
            "name must be lower-case letters, digits and hyphens, starting with a letter or digit, "
            "at most 48 characters.",
        )
    version = document["version"]
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise _reject(where, "version must look like 1.0.0.")
    runtime = document.get("runtime", "iframe")
    if runtime not in JS_RUNTIMES:
        raise _reject(where, f'runtime must be "iframe" or "worker"; found {runtime!r}.')
    entry = document["entry"]
    suffix = ".js" if runtime == "worker" else ".html"
    if (
        not isinstance(entry, str)
        or not _PATH.fullmatch(entry)
        or any(part in ("", ".", "..") for part in entry.split("/"))
        or not entry.endswith(suffix)
        or len(entry) > 128
    ):
        shown = "a .js file" if runtime == "worker" else "an .html file"
        raise _reject(where, f"entry must be a relative path to {shown} inside the folder.")
    host_api = document["host_api"]
    whole = isinstance(host_api, int) and not isinstance(host_api, bool)
    if runtime == "worker" and not (whole and host_api == WORKER_HOST_API):
        raise _reject(
            where, f"a worker plugin declares host_api {WORKER_HOST_API}; found {host_api!r}."
        )
    if runtime == "iframe" and not (whole and host_api in HOST_API_VERSIONS):
        raise _reject(
            where,
            f"host_api must be 1, 2 or 3; found {host_api!r}. "
            f"This core serves host API {', '.join(map(str, HOST_API_VERSIONS))} to an iframe "
            f'plugin; host_api {WORKER_HOST_API} needs runtime "worker".',
        )
    icon = document.get("icon", "plugin")
    if not isinstance(icon, str) or not _ICON.fullmatch(icon):
        raise _reject(where, "icon must be one word of lower-case letters, digits and hyphens.")
    permissions = document.get("permissions", [])
    if (
        not isinstance(permissions, list)
        or len(set(map(str, permissions))) != len(permissions)
        or not all(isinstance(p, str) and p in JS_PERMISSIONS for p in permissions)
    ):
        raise _reject(
            where,
            f"permissions must be a list without repeats from: "
            f"{', '.join(sorted(JS_PERMISSIONS))}.",
        )
    held_local = sorted(JS_LOCAL_PERMISSIONS.intersection(permissions))
    if held_local and host_api < 2:
        raise _reject(
            where,
            f"permissions {', '.join(held_local)} need host_api 2; a plugin that declares "
            "host_api 1 sees no local-data method.",
        )
    held_broker = sorted(JS_BROKER_PERMISSIONS.intersection(permissions))
    if held_broker and host_api < 3:
        raise _reject(
            where,
            "permission broker.read needs host_api 3; a plugin that declares a lower host_api "
            "sees no broker method.",
        )
    connect = document.get("connect", [])
    if not isinstance(connect, list) or len(connect) > _MAX_LIST:
        raise _reject(where, f"connect must be a list of at most {_MAX_LIST} origins.")
    origins = tuple(_origin(where, item) for item in connect)
    if len(set(origins)) != len(origins):
        raise _reject(where, "connect repeats an origin.")
    if held_local and origins:
        raise _reject(
            where,
            f"permissions {', '.join(held_local)} read local data, so connect must be empty: "
            "a plugin that reads local data cannot reach the network.",
        )
    if held_broker and origins:
        raise _reject(
            where,
            "permission broker.read reads a connected account, so connect must be empty: a "
            "plugin that reads an account cannot reach the network.",
        )
    return JsPluginManifest(
        name=name,
        title=_text(where, document["title"], "title", limit=80),
        version=version,
        entry=entry,
        icon=icon,
        host_api=host_api,
        permissions=tuple(permissions),
        connect=origins,
        sends=_text(where, document["sends"], "sends", limit=_MAX_SENDS),
        runtime=runtime,
    )


def load_plugin_schema() -> dict[str, Any]:
    """The JSON Schema of ``vth-plugin.json`` and of the host API messages, as shipped."""
    text = resources.files("vector_trading.extensions").joinpath("vth-plugin.schema.json")
    return cast(dict[str, Any], json.loads(text.read_text(encoding="utf-8")))
