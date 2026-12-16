"""``scripts/docker_files.sh``: which compose files ``make docker-up`` uses and the lines it prints."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "docker_files.sh"


@pytest.fixture
def fake_docker(tmp_path: Path) -> Path:
    """A ``docker`` that knows the network only when ``FAKE_NETWORK`` names it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        '#!/bin/sh\n[ "$1 $2" = "network inspect" ] && [ "$3" = "${FAKE_NETWORK:-}" ]\n',
        encoding="utf-8",
    )
    docker.chmod(docker.stat().st_mode | stat.S_IXUSR)
    return bin_dir


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """The folder ``make docker-up`` runs the script in; it holds no compose.override.yaml."""
    folder = tmp_path / "checkout"
    folder.mkdir()
    return folder


def run(fake_docker: Path, mode: str, cwd: Path | None = None, **env: str) -> str:
    base = {"PATH": f"{fake_docker}:/usr/bin:/bin", "HOME": str(fake_docker)}
    done = subprocess.run(
        ["/bin/sh", str(SCRIPT), mode],
        cwd=cwd if cwd is not None else fake_docker,
        env={**base, **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_the_script_is_executable_shell() -> None:
    assert SCRIPT.stat().st_mode & stat.S_IXUSR
    assert SCRIPT.read_text(encoding="utf-8").startswith("#!/bin/sh")


def test_the_traefik_file_is_added_when_the_network_exists(fake_docker: Path) -> None:
    out = run(fake_docker, "files", FAKE_NETWORK="traefik-network")
    assert out.split() == [
        "-p",
        "vector-trading",
        "-f",
        "compose.yaml",
        "-f",
        "compose.traefik.yaml",
    ]


def test_only_the_main_file_without_the_network(fake_docker: Path) -> None:
    main = ["-p", "vector-trading", "-f", "compose.yaml"]
    assert run(fake_docker, "files").split() == main
    assert run(fake_docker, "files", FAKE_NETWORK="another").split() == main


def test_the_network_name_can_be_changed(fake_docker: Path) -> None:
    out = run(fake_docker, "files", FAKE_NETWORK="edge", VT_TRAEFIK_NETWORK="edge")
    assert "compose.traefik.yaml" in out


def test_the_project_name_is_fixed_and_can_be_changed(fake_docker: Path) -> None:
    assert run(fake_docker, "files").split()[:2] == ["-p", "vector-trading"]
    assert run(fake_docker, "files", COMPOSE_PROJECT_NAME="other").split()[:2] == ["-p", "other"]


def test_the_list_of_files_wins(fake_docker: Path) -> None:
    out = run(
        fake_docker,
        "files",
        FAKE_NETWORK="traefik-network",
        VT_COMPOSE_FILES="compose.yaml compose.local.yaml",
    )
    assert out.split() == ["-p", "vector-trading", "-f", "compose.yaml", "-f", "compose.local.yaml"]


def test_the_override_file_is_added_when_it_exists(fake_docker: Path, checkout: Path) -> None:
    (checkout / "compose.override.yaml").write_text("services: {}\n", encoding="utf-8")
    assert run(fake_docker, "files", cwd=checkout).split() == [
        "-p",
        "vector-trading",
        "-f",
        "compose.yaml",
        "-f",
        "compose.override.yaml",
    ]
    behind_traefik = run(fake_docker, "files", cwd=checkout, FAKE_NETWORK="traefik-network")
    assert behind_traefik.split()[2:] == [
        "-f",
        "compose.yaml",
        "-f",
        "compose.traefik.yaml",
        "-f",
        "compose.override.yaml",
    ]


def test_no_override_file_without_it(fake_docker: Path, checkout: Path) -> None:
    assert "compose.override.yaml" not in run(fake_docker, "files", cwd=checkout)


def test_the_list_of_files_also_replaces_the_override(fake_docker: Path, checkout: Path) -> None:
    (checkout / "compose.override.yaml").write_text("services: {}\n", encoding="utf-8")
    out = run(
        fake_docker,
        "files",
        cwd=checkout,
        VT_COMPOSE_FILES="compose.yaml compose.harness.yaml",
    )
    assert out.split() == [
        "-p",
        "vector-trading",
        "-f",
        "compose.yaml",
        "-f",
        "compose.harness.yaml",
    ]


def test_access_without_traefik_shows_the_local_url_only(fake_docker: Path) -> None:
    out = run(fake_docker, "access", VT_PORT="9001")
    assert "http://localhost:9001" in out
    assert "equitysi.local" not in out
    assert "/etc/hosts" not in out


def test_access_behind_traefik_shows_the_name_and_the_hosts_line(fake_docker: Path) -> None:
    out = run(fake_docker, "access", FAKE_NETWORK="traefik-network")
    assert "http://localhost:8976" in out
    assert "http://vector-trading.equitysi.local" in out
    assert "/etc/hosts" in out
    assert "C:\\Windows\\System32\\drivers\\etc\\hosts" in out
    assert out.strip().splitlines()[-1].endswith(" vector-trading.equitysi.local")


def test_access_uses_the_chosen_host_name(fake_docker: Path) -> None:
    out = run(
        fake_docker, "access", FAKE_NETWORK="traefik-network", VT_TRAEFIK_HOST="vth.example.lan"
    )
    assert out.strip().splitlines()[-1].endswith(" vth.example.lan")


def test_an_unknown_mode_is_refused(fake_docker: Path) -> None:
    done = subprocess.run(
        ["/bin/sh", str(SCRIPT), "nope"],
        env={**os.environ, "PATH": f"{fake_docker}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "usage" in done.stderr
