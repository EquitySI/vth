#!/usr/bin/env python3
"""Render the plugin folders of a new venue from ``docs/venue-template``.

Spec 34, section 7. vth holds no connector of a venue: each one is a plugin, and the output has the
layout of the community repository, ``connector/<owner>/<connector id>/`` with ``pyproject.toml``,
``src/`` and ``tests/``. One input (``venue.toml``) describes the venue; the mode is a render flag:

- ``sandbox``: the plugin of ``<venue>-sandbox``, which serves ``SANDBOX``.
- ``live``: the plugin of ``<venue>``, which serves ``LIVE``.
- ``both``: the two folders, each with the same ``_<venue>/`` folder: the signing, the parsers, the
  flow and the stand-in for the tests.

``--out`` is the root of a checkout of that repository. Its own ``make new`` writes the other files of
a plugin (the README, the licence, the Makefile); run it first. The renderer refuses to write inside
the ``vector_trading`` package. The output is deterministic: a second render of the same input is
byte-identical (files are written in sorted order, with no timestamps or absolute paths).
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

MODES = ("sandbox", "live", "both")
DEFAULT_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "docs" / "venue-template"
PLACEHOLDER = re.compile(r"\{\{([a-z0-9_]+)\}\}")
FEATURES = frozenset({"sandbox", "live"})
DEFAULT_OWNER = "your-login"
_ID = re.compile(r"^[a-z0-9-]+$")

#: Where each template goes in the plugin's folder; ``{package}`` is its Python package and
#: ``{venue}`` the folder with the code that both connectors of the venue share.
LAYOUT = {
    "pyproject.toml.tmpl": "pyproject.toml",
    "half.py.tmpl": "{package}/connector.py",
    "wire.py.tmpl": "{package}/{venue}/wire.py",
    "base.py.tmpl": "{package}/{venue}/base.py",
    "testing.py.tmpl": "{package}/{venue}/testing.py",
    "NOTES.md.tmpl": "{package}/{venue}/NOTES.md",
    "test_contract.py.tmpl": "tests/test_contract.py",
}


class RenderError(Exception):
    """A manifest or template the renderer refuses; the message names the fix."""


# ---------------------------------------------------------------------- values


def class_name(venue_id: str) -> str:
    """``example-venue`` -> ``ExampleVenue``."""
    return "".join(part.capitalize() for part in re.split(r"[-_]", venue_id) if part)


def _py_str(value: str) -> str:
    """A Python string literal, deterministic and quote-safe."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _tuple(values: list[str]) -> str:
    if len(values) == 1:
        return f'("{values[0]}",)'
    return "(" + ", ".join(f'"{item}"' for item in values) + ")"


def _markers(values: dict[str, str]) -> str:
    return "{" + ", ".join(f'"{name}": "{value}"' for name, value in sorted(values.items())) + "}"


def _enums(values: list[str], prefix: str) -> str:
    return ", ".join(f"{prefix}.{item}" for item in values)


def _manifest(path: Path, venue_id: str) -> tuple[dict[str, Any], str]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise RenderError(f"cannot read {path}: {error}") from None
    except tomllib.TOMLDecodeError as error:
        raise RenderError(f"{path} is not valid TOML: {error}") from None
    if not isinstance(data.get("id"), str) or not _ID.match(data["id"]):
        raise RenderError(f"{path}: id must be lowercase [a-z0-9-]+, got {data.get('id')!r}.")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        raise RenderError(f"{path}: name is required.")
    data["id"] = venue_id
    for section in ("hosts", "base_urls", "markers", "capabilities"):
        if not isinstance(data.get(section), dict):
            raise RenderError(f"{path}: [{section}] is required.")
    return data, path.read_text(encoding="utf-8")


def _environments(manifest: dict[str, Any]) -> list[str]:
    raw = manifest.get("environments")
    if not isinstance(raw, list) or not raw or any(item not in ("SANDBOX", "LIVE") for item in raw):
        raise RenderError(
            'venue.toml: environments must be a non-empty list of "SANDBOX" and/or "LIVE".'
        )
    return [str(item) for item in raw]


def _hosts(manifest: dict[str, Any], environment: str) -> list[str]:
    raw = manifest["hosts"].get(environment, [])
    if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
        raise RenderError(f"venue.toml: hosts.{environment} must be a list of host names.")
    return [item.lower() for item in raw]


def _validate(manifest: dict[str, Any], mode: str) -> None:
    """The renderer's refusals; each message names the fix (Spec 34, section 7)."""
    environments = _environments(manifest)
    sandbox_hosts = _hosts(manifest, "SANDBOX")
    live_hosts = _hosts(manifest, "LIVE")
    markers = manifest["markers"]
    if mode in ("live", "both") and "LIVE" not in environments:
        raise RenderError(f'--mode {mode} needs "LIVE" in venue.toml environments.')
    if mode in ("sandbox", "both") and "SANDBOX" not in environments:
        raise RenderError(f'--mode {mode} needs "SANDBOX" in venue.toml environments.')
    if mode == "both" and not live_hosts:
        raise RenderError(
            "--mode both needs a non-empty hosts.LIVE: the live connector resolves a host. "
            "Quote the table from the venue's documentation."
        )
    if mode == "live" and not live_hosts:
        raise RenderError("--mode live needs a non-empty hosts.LIVE.")
    if mode in ("live", "both") and not isinstance(manifest["base_urls"].get("LIVE"), str):
        raise RenderError(f"--mode {mode} needs base_urls.LIVE.")
    if mode in ("sandbox", "both"):
        if not sandbox_hosts:
            raise RenderError("--mode sandbox needs a non-empty hosts.SANDBOX.")
        if not isinstance(manifest["base_urls"].get("SANDBOX"), str):
            raise RenderError("--mode sandbox needs base_urls.SANDBOX.")
        shared = bool(set(sandbox_hosts) & set(live_hosts))
        if shared and not markers:
            raise RenderError(
                "a SANDBOX host is also a LIVE host, so the venue needs a marker in "
                "venue.toml [markers] (the OKX failure: without it every sandbox request looks "
                "live). Declare the exact header, or use the distinct sandbox host."
            )
        if not shared and not live_hosts and mode == "both":
            raise RenderError(
                "--mode both needs hosts.LIVE even when the sandbox host is distinct."
            )


def _values(manifest: dict[str, Any], owner: str, environment: str) -> dict[str, str]:
    """Every placeholder of the plugin that serves ``environment``."""
    venue_id = str(manifest["id"])
    cls = class_name(venue_id)
    connector_id = f"{venue_id}-sandbox" if environment == "SANDBOX" else venue_id
    capabilities = manifest["capabilities"]
    for key in ("markets", "order_types", "tifs"):
        if not isinstance(capabilities.get(key), list) or not capabilities[key]:
            raise RenderError(f"venue.toml: capabilities.{key} must be a non-empty list.")
    return {
        "connector_id": connector_id,
        "owner": owner,
        "package": _package(venue_id),
        "module": f"vth.community_{_package(owner)}.{_package(connector_id)}",
        "flow_class": f"{cls}Base",
        "half_class": f"{cls}{'Live' if environment == 'LIVE' else 'Sandbox'}",
        "name": str(manifest["name"]),
        "version": str(manifest.get("version", "0.1.0")),
        "description": _py_str(str(manifest.get("description", ""))),
        "environment": environment,
        "hosts_sandbox": _tuple(_hosts(manifest, "SANDBOX")),
        "hosts_live": _tuple(_hosts(manifest, "LIVE")),
        "plugin_hosts": ", ".join(f'"{host}"' for host in _hosts(manifest, environment)),
        "markers": _markers({str(k): str(v) for k, v in manifest["markers"].items()}),
        "base_url": str(manifest["base_urls"].get(environment, "")),
        "markets": ", ".join(f'"{item}"' for item in capabilities["markets"]),
        "order_types": _enums([str(item) for item in capabilities["order_types"]], "OrderType"),
        "tifs": _enums([str(item) for item in capabilities["tifs"]], "TimeInForce"),
        "supports_cancel": _bool(capabilities.get("supports_cancel", True), "supports_cancel"),
        "supports_partial_fill": _bool(
            capabilities.get("supports_partial_fill", False), "supports_partial_fill"
        ),
        "supports_stream": _bool(capabilities.get("supports_stream", False), "supports_stream"),
        "supports_quote": _bool(capabilities.get("supports_quote", False), "supports_quote"),
        "instrument_source": str(capabilities.get("instrument_source", "venue")),
        "capability_notes": str(capabilities.get("notes", "")).replace('"', "'"),
    }


def _bool(value: Any, key: str) -> str:
    if not isinstance(value, bool):
        raise RenderError(f"venue.toml: capabilities.{key} must be a boolean, got {value!r}.")
    return "True" if value else "False"


# ---------------------------------------------------------------------- rendering


def _conditionals(text: str, features: frozenset[str]) -> str:
    """Drop the lines of a ``# IF:<feature>`` / ``# ELSE:`` / ``# ENDIF`` block that do not apply.

    Blocks may nest; the feature is the connector's environment (``sandbox`` or ``live``), not the
    mode, so one template serves both.
    """
    output: list[str] = []
    stack: list[bool] = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("# IF:"):
            if stack and not stack[-1]:
                stack.append(False)
                continue
            name = stripped[len("# IF:") :].strip()
            if name not in FEATURES:
                raise RenderError(f"template condition names unknown feature {name!r}.")
            stack.append(name in features)
            continue
        if stripped == "# ELSE:":
            if not stack:
                raise RenderError("template has # ELSE: with no # IF.")
            parent = all(flag for flag in stack[:-1])
            stack[-1] = parent and not stack[-1]
            continue
        if stripped == "# ENDIF":
            if not stack:
                raise RenderError("template has # ENDIF with no # IF.")
            stack.pop()
            continue
        if all(stack):
            output.append(line)
    if stack:
        raise RenderError("template has an unclosed # IF.")
    return "".join(output)


def _substitute(text: str, values: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise RenderError(f"template placeholder {{{{{key}}}}} has no value.")
        return values[key]

    return PLACEHOLDER.sub(replace, text)


def _render(template_dir: Path, name: str, values: dict[str, str]) -> str:
    path = template_dir / name
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise RenderError(f"cannot read template {path}: {error}") from None
    return _substitute(_conditionals(text, frozenset({values["environment"].lower()})), values)


def _package(name: str) -> str:
    return name.replace("-", "_")


def _plugin_files(
    template_dir: Path, manifest: dict[str, Any], owner: str, environment: str
) -> dict[str, str]:
    """The files of one plugin folder, relative to the repository's root.

    A package marker holds no import: a broken module must fail the test that names the rule."""
    values = _values(manifest, owner, environment)
    root = f"connector/{owner}/{values['connector_id']}"
    package = "src/" + values["module"].replace(".", "/")
    venue = f"_{values['package']}"
    rendered = {
        f"{root}/{place.format(package=package, venue=venue)}": _render(template_dir, name, values)
        for name, place in LAYOUT.items()
    }
    rendered[f"{root}/{package}/__init__.py"] = (
        f'"""The connector ``{values["connector_id"]}``; its class is in ``connector.py``."""\n'
    )
    rendered[f"{root}/{package}/{venue}/__init__.py"] = (
        f'"""What every connector of {values["name"]} shares; see ``NOTES.md``."""\n'
    )
    return rendered


def _manifest_text(raw: str, source_id: str, venue_id: str) -> str:
    """The venue's own manifest in the output, with the rendered id (the one input, copied)."""
    return raw.replace(f'id = "{source_id}"', f'id = "{venue_id}"', 1)


def _in_core(out: Path) -> bool:
    """Whether ``out`` is in a folder of the ``vector_trading`` package: no venue code goes there."""
    folder = out.resolve()
    return any(
        path.name == "vector_trading" and (path / "connectors" / "registry.py").is_file()
        for path in (folder, *folder.parents)
    )


def render(
    mode: str,
    venue_id: str,
    out: Path,
    template_dir: Path = DEFAULT_TEMPLATE_DIR,
    owner: str = DEFAULT_OWNER,
) -> dict[str, str]:
    """Render ``mode`` for ``venue_id`` into ``out``; return ``{relative path: text}``."""
    if mode not in MODES:
        raise RenderError(f"mode must be one of {', '.join(MODES)}, got {mode!r}.")
    if not _ID.match(venue_id) or not venue_id[0].isalpha():
        raise RenderError(
            f"venue id must be lowercase [a-z0-9-]+ starting with a letter (it becomes a class "
            f"name), got {venue_id!r}."
        )
    if venue_id.endswith("-sandbox"):
        raise RenderError("--venue takes the venue's own id; the mode adds '-sandbox'.")
    if not _ID.match(owner) or not owner[0].isalnum():
        raise RenderError(f"--owner must be a GitHub login in lower case, got {owner!r}.")
    if _in_core(out):
        raise RenderError(
            "a venue's code is a plugin, never a part of vector_trading. Point --out at a checkout "
            "of the community repository, or at an empty folder."
        )
    manifest_path = template_dir / "venue.toml"
    manifest, raw = _manifest(manifest_path, venue_id)
    source_id = str(tomllib.loads(raw)["id"])
    _validate(manifest, mode)
    served = {"sandbox": ("SANDBOX",), "live": ("LIVE",), "both": ("LIVE", "SANDBOX")}[mode]
    text = _manifest_text(raw, source_id, venue_id)
    files: dict[str, str] = {}
    for environment in served:
        found = _plugin_files(template_dir, manifest, owner, environment)
        files |= found
        root = next(iter(found)).rpartition("/")[0]  # the first file is the plugin's pyproject.toml
        files[f"{root}/docs/venue.toml"] = text
    out.mkdir(parents=True, exist_ok=True)
    for name in sorted(files):
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(files[name], encoding="utf-8", newline="\n")
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument(
        "--venue", required=True, help="the venue's id, which its live connector has"
    )
    parser.add_argument(
        "--owner", default=DEFAULT_OWNER, help="your GitHub login, lower case: the plugin's owner"
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="a checkout of the community repository, or an empty folder",
    )
    parser.add_argument(
        "--template-dir",
        type=Path,
        default=DEFAULT_TEMPLATE_DIR,
        help="the template directory (default: docs/venue-template next to this script)",
    )
    args = parser.parse_args(argv)
    try:
        files = render(args.mode, args.venue, args.out, args.template_dir, args.owner)
    except RenderError as error:
        print(f"render_venue_template: {error}", file=sys.stderr)
        return 2
    for name in sorted(files):
        print(args.out / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
