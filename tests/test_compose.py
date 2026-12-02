"""The compose files: the home is one mounted folder, the address comes from variables, and the
Traefik override has a default host (Spec 26 section 4.7, docs/docker.md, docs/server_access.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
HOST_VARIABLE = "${VT_TRAEFIK_HOST:-"
DEFAULT_HOST = "vector-trading.equitysi.local"
RULE = "traefik.http.routers.vector-trading.rule"


def _load(name: str) -> dict[str, Any]:
    doc = yaml.safe_load((ROOT / name).read_text())
    assert isinstance(doc, dict), f"{name} root must be a mapping"
    return doc


def _app(doc: dict[str, Any]) -> dict[str, Any]:
    service = doc["services"]["app"]
    assert isinstance(service, dict)
    return service


def _pairs(items: list[str]) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for item in items:
        key, _, value = item.partition("=")
        pairs[key] = value
    return pairs


def test_default_compose_adds_no_proxy_settings() -> None:
    doc = _load("compose.yaml")
    app = _app(doc)
    assert "networks" not in doc
    assert "networks" not in app
    assert "labels" not in app
    assert "VT_ALLOWED_HOSTS" not in _pairs(app["environment"])


def test_default_compose_publishes_the_address_from_two_variables() -> None:
    app = _app(_load("compose.yaml"))
    assert app["ports"] == ["${VT_HOST:-0.0.0.0}:${VT_PORT:-8976}:${VT_PORT:-8976}"]


def test_default_compose_mounts_one_home_folder() -> None:
    app = _app(_load("compose.yaml"))
    assert app["volumes"] == ["${VT_HOME_DIR:-${HOME}/.vth}:/vth"]
    environment = _pairs(app["environment"])
    assert environment["VT_HOME"] == "/vth"
    # inside the container the server listens on every address; VT_HOST only picks the published one
    assert environment["VT_HOST"] == "0.0.0.0"  # noqa: S104
    assert environment["VT_PORT"] == "${VT_PORT:-8976}"
    assert sorted(environment) == ["HOME", "VT_HOME", "VT_HOST", "VT_PORT"]


def test_default_compose_keeps_the_service() -> None:
    app = _app(_load("compose.yaml"))
    assert app["image"] == "vth:latest"
    assert app["container_name"] == "vth"
    assert app["user"] == "${VT_UID:-1000}:${VT_GID:-1000}"


def test_default_compose_builds_the_image_and_never_pulls_it() -> None:
    app = _app(_load("compose.yaml"))
    assert app["build"] == "."
    assert app["pull_policy"] == "build"


def test_override_keeps_the_build_and_pull_policy() -> None:
    app = _app(_load("compose.traefik.yaml"))
    assert "image" not in app
    assert "build" not in app
    assert "pull_policy" not in app


def test_override_holds_the_traefik_route() -> None:
    doc = _load("compose.traefik.yaml")
    app = _app(doc)
    assert doc["networks"] == {"traefik-network": {"external": True}}
    assert app["networks"] == ["traefik-network"]
    labels = _pairs(app["labels"])
    assert labels["traefik.enable"] == "true"
    assert labels["traefik.docker.network"] == "traefik-network"
    assert labels["traefik.http.routers.vector-trading.entrypoints"] == "web"
    assert (
        labels["traefik.http.services.vector-trading.loadbalancer.server.port"]
        == "${VT_PORT:-8976}"
    )
    assert "ports" not in app


def test_override_reads_one_host_variable_with_a_default_domain() -> None:
    app = _app(_load("compose.traefik.yaml"))
    allowed = _pairs(app["environment"])["VT_ALLOWED_HOSTS"]
    rule = _pairs(app["labels"])[RULE]
    assert allowed == f"{HOST_VARIABLE}{DEFAULT_HOST}}}"
    assert rule == f"Host(`{allowed}`)"
