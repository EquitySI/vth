"""The default compose file is local only; the Traefik override reads its host from the
environment (Spec 26 section 4.7, docs/server_access.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
HOST_VARIABLE = "${VT_TRAEFIK_HOST:?"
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


def test_default_compose_is_local_only() -> None:
    doc = _load("compose.yaml")
    app = _app(doc)
    assert "networks" not in doc
    assert "networks" not in app
    assert "labels" not in app
    assert "VT_ALLOWED_HOSTS" not in _pairs(app["environment"])
    assert app["ports"] == ["127.0.0.1:8000:8000"]


def test_default_compose_keeps_the_service() -> None:
    app = _app(_load("compose.yaml"))
    assert app["image"] == "vth:latest"
    assert app["container_name"] == "vth"
    assert app["user"] == "1000:1000"
    assert app["volumes"] == [
        "./alphas:/app/alphas",
        "./data:/app/data",
        "./profiles:/app/profiles",
    ]
    environment = _pairs(app["environment"])
    assert sorted(environment) == ["HOME", "VT_HOME"]
    assert environment["VT_HOME"] == "/app"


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
    assert labels["traefik.http.services.vector-trading.loadbalancer.server.port"] == "8000"
    assert "ports" not in app


def test_override_reads_one_host_variable() -> None:
    app = _app(_load("compose.traefik.yaml"))
    allowed = _pairs(app["environment"])["VT_ALLOWED_HOSTS"]
    rule = _pairs(app["labels"])[RULE]
    assert allowed.startswith(HOST_VARIABLE)
    assert rule == f"Host(`{allowed}`)"
