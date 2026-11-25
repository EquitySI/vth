#!/usr/bin/env python3
"""Render a venue skeleton from ``docs/venue-template`` for one of the three modes.

Spec 34, section 7. One input (``venue.toml``) describes what both halves share; the mode is a
render flag, never a second copy:

- ``sandbox``: the core half — ``wire.py``, ``base.py``, ``sandbox.py``, ``testing.py``.
- ``live``: the external, LIVE-only half as one self-contained ``client.py`` that imports only
  the public ``vector_trading.connectors`` API (the SSI shape).
- ``both``: the core half under ``core/`` and the external live half under ``external/``.

The output is deterministic: a second render of the same input is byte-identical (files are
written in sorted order, with no timestamps or absolute paths).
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
CORE = frozenset({"core"})
LIVE = frozenset({"live"})
WHOLE = LIVE | {"whole"}
EXTERN = LIVE | {"extern"}
FEATURES = frozenset({"core", "live", "whole", "extern"})
_ID = re.compile(r"^[a-z0-9-]+$")
_FUTURE = "from __future__ import annotations\n"

TEMPLATES = ("wire.py.tmpl", "base.py.tmpl", "half.py.tmpl", "testing.py.tmpl", "NOTES.md.tmpl")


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
            "--mode both needs a non-empty hosts.LIVE: the external live half resolves a host. "
            "Quote the table from the venue's documentation."
        )
    if mode == "live":
        if not live_hosts:
            raise RenderError("--mode live needs a non-empty hosts.LIVE.")
        if not isinstance(manifest["base_urls"].get("LIVE"), str):
            raise RenderError("--mode live needs base_urls.LIVE.")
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


def _values(manifest: dict[str, Any], mode: str, half: str) -> dict[str, str]:
    """Every placeholder for one rendered file; ``half`` is ``sandbox``, ``live`` or ``both``."""
    venue_id = str(manifest["id"])
    cls = class_name(venue_id)
    environment = "LIVE" if half == "live" else "SANDBOX"
    capabilities = manifest["capabilities"]
    for key in ("markets", "order_types", "tifs"):
        if not isinstance(capabilities.get(key), list) or not capabilities[key]:
            raise RenderError(f"venue.toml: capabilities.{key} must be a non-empty list.")
    return {
        "id": venue_id,
        "class": cls,
        "flow_class": f"{cls}Base",
        "half_class": f"{cls}{'Live' if environment == 'LIVE' else 'Sandbox'}",
        "name": str(manifest["name"]),
        "version": str(manifest.get("version", "0.1.0")),
        "description": _py_str(str(manifest.get("description", ""))),
        "mode": mode,
        "environment": environment,
        "config_environment": environment,
        "test_suffix": "Live" if environment == "LIVE" else "Sandbox",
        "half_module": "client" if environment == "LIVE" else "sandbox",
        "mapping_target": _package(venue_id) + (".client" if environment == "LIVE" else ".wire"),
        "hosts_sandbox": _tuple(_hosts(manifest, "SANDBOX")),
        "hosts_live": _tuple(_hosts(manifest, "LIVE")),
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
        "wire_path": str(manifest.get("wire", {}).get("path", f"{venue_id}/wire.py")),
    }


def _bool(value: Any, key: str) -> str:
    if not isinstance(value, bool):
        raise RenderError(f"venue.toml: capabilities.{key} must be a boolean, got {value!r}.")
    return "True" if value else "False"


# ---------------------------------------------------------------------- rendering


def _conditionals(text: str, features: frozenset[str]) -> str:
    """Drop the lines of a ``# IF:<feature>`` / ``# ELSE:`` / ``# ENDIF`` block that do not apply.

    Blocks may nest; the feature is the render context (``core`` or ``live``), not the mode, so a
    template has one source for both sides.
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


def _render(
    template_dir: Path,
    name: str,
    values: dict[str, str],
    features: frozenset[str] = frozenset(),
    *,
    drop_future: bool = False,
) -> str:
    path = template_dir / name
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise RenderError(f"cannot read template {path}: {error}") from None
    rendered = _substitute(_conditionals(text, features), values)
    if drop_future:
        rendered = rendered.replace(_FUTURE, "")
    return rendered


def _package(venue_id: str) -> str:
    return venue_id.replace("-", "_")


def _init_text(venue_id: str, mode: str) -> str:
    """A package marker with no eager import: a broken module must not defeat the mutation test."""
    return (
        f'"""The rendered {venue_id} {mode} skeleton; see NOTES.md next to this file and '
        f"venue.toml in the render root.\n\nEvery module is imported explicitly by the code "
        f'that needs it.\n"""\n'
    )


def _file_list(files: list[str]) -> str:
    return "\n".join(sorted(files))


def _core_files(
    template_dir: Path,
    manifest: dict[str, Any],
    mode: str,
    prefix: str,
) -> dict[str, str]:
    """The core half: wire, base, sandbox declaration, contract case and notes."""
    values = _values(manifest, mode, "sandbox")
    cls = values["class"]
    values["half_base_import"] = f"from .base import {cls}Base"
    base_values = {**values, "base_parent": "VenueBase", "base_markers": "MARKERS"}
    values["mapping_target"] = f"{_package(str(manifest['id']))}.wire"
    base_values["mapping_target"] = values["mapping_target"]
    rendered = {
        f"{prefix}wire.py": _render(template_dir, "wire.py.tmpl", values),
        f"{prefix}base.py": _render(template_dir, "base.py.tmpl", base_values, CORE),
        f"{prefix}sandbox.py": _render(template_dir, "half.py.tmpl", values),
        f"{prefix}testing.py": _render(template_dir, "testing.py.tmpl", values, CORE),
    }
    notes_values = {
        **values,
        "file_list": _file_list(
            ["__init__.py", "wire.py", "base.py", "sandbox.py", "testing.py", "NOTES.md"]
        ),
    }
    rendered[f"{prefix}NOTES.md"] = _render(template_dir, "NOTES.md.tmpl", notes_values, CORE)
    return rendered


def _live_values(manifest: dict[str, Any], mode: str) -> dict[str, str]:
    values = _values(manifest, mode, "live")
    cls = values["class"]
    values["half_base_import"] = (
        f"from vector_trading.connectors.venues.{_package(values['id'])}.base import {cls}Base"
    )
    return values


def _live_package(
    template_dir: Path,
    manifest: dict[str, Any],
    mode: str,
) -> dict[str, str]:
    """The external live half as one module importing the core base it inherits."""
    values = _live_values(manifest, mode)
    package = f"{_package(str(manifest['id']))}_live"
    values["mapping_target"] = (
        f"vector_trading.connectors.venues.{_package(str(manifest['id']))}.wire"
    )
    rendered = {
        f"external/{package}/client.py": _render(template_dir, "half.py.tmpl", values),
        f"external/{package}/testing.py": _render(template_dir, "testing.py.tmpl", values, EXTERN),
    }
    notes_values = {
        **values,
        "file_list": _file_list(["__init__.py", "client.py", "testing.py", "NOTES.md"]),
    }
    rendered[f"external/{package}/NOTES.md"] = _render(
        template_dir, "NOTES.md.tmpl", notes_values, EXTERN
    )
    rendered[f"external/{package}/__init__.py"] = _init_text(str(manifest["id"]), mode)
    return rendered


def _live_only_files(
    template_dir: Path,
    manifest: dict[str, Any],
    mode: str,
) -> dict[str, str]:
    """One self-contained ``client.py``: wire mapping + flow + LIVE declaration (the SSI shape)."""
    values = _live_values(manifest, mode)
    package = _package(str(manifest["id"]))
    values["half_base_import"] = ""
    values["mapping_target"] = f"{package}.client"
    base_values = {**values, "base_parent": "Connector", "base_markers": "{}"}
    client = (
        _render(template_dir, "wire.py.tmpl", values)
        + "\n"
        + _render(template_dir, "base.py.tmpl", base_values, frozenset(), drop_future=True)
        + "\n"
        + _render(template_dir, "half.py.tmpl", values, frozenset(), drop_future=True)
    )
    package = _package(str(manifest["id"]))
    rendered = {
        f"{package}/__init__.py": _init_text(str(manifest["id"]), mode),
        f"{package}/client.py": client,
        f"{package}/testing.py": _render(template_dir, "testing.py.tmpl", values, WHOLE),
    }
    notes_values = {
        **values,
        "file_list": _file_list(["__init__.py", "client.py", "testing.py", "NOTES.md"]),
    }
    rendered[f"{package}/NOTES.md"] = _render(template_dir, "NOTES.md.tmpl", notes_values, WHOLE)
    return rendered


def _manifest_text(raw: str, source_id: str, venue_id: str) -> str:
    """The venue's own manifest in the output, with the rendered id (the one input, copied)."""
    if source_id == venue_id:
        return raw
    text = raw.replace(f'id = "{source_id}"', f'id = "{venue_id}"', 1)
    return text.replace(f'"{source_id}/', f'"{venue_id}/')


def render(
    mode: str,
    venue_id: str,
    out: Path,
    template_dir: Path = DEFAULT_TEMPLATE_DIR,
) -> dict[str, str]:
    """Render ``mode`` for ``venue_id`` into ``out``; return ``{relative path: text}``."""
    if mode not in MODES:
        raise RenderError(f"mode must be one of {', '.join(MODES)}, got {mode!r}.")
    if not _ID.match(venue_id) or not venue_id[0].isalpha():
        raise RenderError(
            f"venue id must be lowercase [a-z0-9-]+ starting with a letter (it becomes a class "
            f"name), got {venue_id!r}."
        )
    manifest_path = template_dir / "venue.toml"
    manifest, raw = _manifest(manifest_path, venue_id)
    source_id = str(tomllib.loads(raw)["id"])
    _validate(manifest, mode)
    package = _package(venue_id)
    if mode == "sandbox":
        files = _core_files(template_dir, manifest, mode, f"{package}/")
        files[f"{package}/__init__.py"] = _init_text(venue_id, mode)
    elif mode == "both":
        files = _core_files(template_dir, manifest, mode, f"core/{package}/")
        files[f"core/{package}/__init__.py"] = _init_text(venue_id, mode)
        files.update(_live_package(template_dir, manifest, mode))
    else:
        files = _live_only_files(template_dir, manifest, mode)
    files["venue.toml"] = _manifest_text(raw, source_id, venue_id)
    out.mkdir(parents=True, exist_ok=True)
    for name in sorted(files):
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(files[name], encoding="utf-8", newline="\n")
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--venue", required=True, help="the connector id to render")
    parser.add_argument("--out", required=True, type=Path, help="the output directory")
    parser.add_argument(
        "--template-dir",
        type=Path,
        default=DEFAULT_TEMPLATE_DIR,
        help="the template directory (default: docs/venue-template next to this script)",
    )
    args = parser.parse_args(argv)
    try:
        files = render(args.mode, args.venue, args.out, args.template_dir)
    except RenderError as error:
        print(f"render_venue_template: {error}", file=sys.stderr)
        return 2
    for name in sorted(files):
        print(args.out / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
