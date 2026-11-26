"""Every Traefik router name of a compose service is in its ``VT_ALLOWED_HOSTS`` (Spec 26
section 4.7): a name the router sends to the server that the server does not list gets 400."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
RULE_LABEL = re.compile(r"^traefik\.http\.routers\.[^.]+\.rule$")
HOST_CALL = re.compile(r"Host\(([^)]*)\)")
QUOTED = re.compile(r"`([^`]*)`")


def _pairs(value: Any) -> dict[str, str]:
    """``labels`` and ``environment`` may be a list of ``KEY=VALUE`` or a mapping."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return {str(k): "" if v is None else str(v) for k, v in value.items()}
    pairs: dict[str, str] = {}
    for item in value:
        key, _, val = str(item).partition("=")
        pairs[key.strip()] = val.strip()
    return pairs


def _router_names(labels: dict[str, str]) -> set[str]:
    names: set[str] = set()
    for key, rule in labels.items():
        if RULE_LABEL.match(key):
            for call in HOST_CALL.findall(rule):
                names.update(n.lower() for n in QUOTED.findall(call))
    return names


def _allowed(environment: dict[str, str]) -> set[str]:
    text = environment.get("VT_ALLOWED_HOSTS", "")
    return {item.strip().lower() for item in text.split(",") if item.strip()}


def mismatches(files: list[Path]) -> list[str]:
    """One line per service whose router names differ from its listed names."""
    found: list[str] = []
    for path in files:
        doc = yaml.safe_load(path.read_text()) or {}
        for name, service in (doc.get("services") or {}).items():
            routers = _router_names(_pairs(service.get("labels")))
            listed = _allowed(_pairs(service.get("environment")))
            if routers != listed:
                found.append(f"{path.name}:{name}: routers {sorted(routers)} != {sorted(listed)}")
    return found


def test_root_compose_files_list_their_router_names() -> None:
    files = sorted(ROOT.glob("compose*.yaml"))
    assert files, "no compose file at the repository root"
    assert mismatches(files) == []


def test_the_router_name_is_listed_today() -> None:
    names: set[str] = set()
    for path in sorted(ROOT.glob("compose*.yaml")):
        doc = yaml.safe_load(path.read_text()) or {}
        for service in (doc.get("services") or {}).values():
            names |= _allowed(_pairs(service.get("environment")))
    assert "vector-trading.equitysi.local" in names


MAIN = """
services:
  app:
    image: x
    environment: {environment}
{labels}
"""


@pytest.mark.parametrize("env_as_list", [True, False])
@pytest.mark.parametrize("labels_as_list", [True, False])
def test_both_layouts(tmp_path: Path, env_as_list: bool, labels_as_list: bool) -> None:
    rule = "Host(`a.example`) || Host(`B.example`, `c.example`)"
    env = (
        '["VT_HOME=/app", "VT_ALLOWED_HOSTS=a.example,b.example,c.example"]'
        if env_as_list
        else '{VT_HOME: /app, VT_ALLOWED_HOSTS: "a.example, b.example, c.example"}'
    )
    if labels_as_list:
        labels = f'    labels: ["traefik.http.routers.r.rule={rule}", "traefik.enable=true"]'
    else:
        labels = f'    labels: {{"traefik.http.routers.r.rule": "{rule}", traefik.enable: "true"}}'
    # One file holds everything (today's layout) ...
    single = tmp_path / "compose.yaml"
    single.write_text(MAIN.format(environment=env, labels=labels))
    assert mismatches([single]) == []
    # ... or a second file holds the labels and the line (the Traefik overlay layout).
    split = tmp_path / "split"
    split.mkdir()
    (split / "compose.yaml").write_text(MAIN.format(environment='["VT_HOME=/app"]', labels=""))
    (split / "compose.traefik.yaml").write_text(MAIN.format(environment=env, labels=labels))
    assert mismatches(sorted(split.glob("compose*.yaml"))) == []


def test_a_missing_name_is_found(tmp_path: Path) -> None:
    path = tmp_path / "compose.yaml"
    path.write_text(
        MAIN.format(
            environment='["VT_ALLOWED_HOSTS=a.example"]',
            labels='    labels: ["traefik.http.routers.r.rule=Host(`b.example`)"]',
        )
    )
    assert mismatches([path]) == ["compose.yaml:app: routers ['b.example'] != ['a.example']"]
    path.write_text(
        MAIN.format(
            environment='["VT_HOME=/app"]',
            labels='    labels: ["traefik.http.routers.r.rule=Host(`b.example`)"]',
        )
    )
    assert mismatches([path]) == ["compose.yaml:app: routers ['b.example'] != []"]
