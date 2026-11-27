"""Version check and self-update: the service, ``pbt update`` and the HTTP routes (UPD-02).

Nothing here uses the network or runs pip: GitHub is a mock transport and pip a recorder.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app as cli_app
from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.server.app import create_app
from vector_trading.services import updater
from vector_trading.services.settings import load_settings
from vector_trading.services.sources.base import USER_AGENT, Http
from vector_trading.version import __version__

BASE = "https://github.com/EquitySI/vth-oss/releases/download/v9.0.0/"
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/1/"
WHEEL_BYTES = b"not really a wheel" * 100


def host_wheel(version: str = "9.0.0") -> str:
    """A wheel name that the machine running the tests accepts."""
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        tag = "macosx_11_0_universal2"
    elif sys.platform == "win32":
        tag = "win_arm64" if machine == "arm64" else "win_amd64"
    else:
        libc = "manylinux_2_28" if platform.libc_ver()[0] == "glibc" else "musllinux_1_2"
        tag = f"{libc}_{ {'amd64': 'x86_64', 'arm64': 'aarch64'}.get(machine, machine) }"
    return f"vector_trading-{version}-cp311-abi3-{tag}.whl"


def release(
    tag: str = "v9.0.0",
    *,
    assets: dict[str, str] | None = None,
    prerelease: bool = False,
    draft: bool = False,
) -> dict[str, Any]:
    return {
        "tag_name": tag,
        "prerelease": prerelease,
        "draft": draft,
        "html_url": f"https://github.com/EquitySI/vth-oss/releases/tag/{tag}",
        "published_at": "2026-11-01T00:00:00Z",
        "body": "notes",
        "assets": [
            {"name": name, "browser_download_url": url, "size": 10}
            for name, url in (assets or {}).items()
        ],
    }


@dataclass
class GitHub:
    """The release API and the asset hosts, in memory."""

    latest: dict[str, Any] | None = None
    releases: list[dict[str, Any]] | None = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)
    redirects: dict[str, str] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if request.url.host == "api.github.com":
            body: Any = self.latest if request.url.path.endswith("/latest") else self.releases
            return httpx.Response(404 if body is None else 200, json=body or [])
        if url in self.redirects:
            return httpx.Response(302, headers={"Location": self.redirects[url]})
        if url in self.files:
            return httpx.Response(200, content=self.files[url])
        return httpx.Response(404)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def http(self, cancel: Any = None, log: Any = None) -> Http:
        return Http(transport=self.transport, cancel=cancel, retries=0, sleep=lambda s: None)


def published(sums: str | None = "good") -> GitHub:
    """A release 9.0.0 with a wheel behind a CDN redirect and (by default) correct checksums."""
    name = host_wheel()
    assets = {name: BASE + name}
    hub = GitHub()
    hub.redirects[BASE + name] = CDN + "wheel?sig=secret"
    hub.files[CDN + "wheel?sig=secret"] = WHEEL_BYTES
    if sums is not None:
        digest = hashlib.sha256(WHEEL_BYTES).hexdigest() if sums == "good" else "0" * 64
        assets["SHA256SUMS.txt"] = BASE + "SHA256SUMS.txt"
        hub.files[BASE + "SHA256SUMS.txt"] = f"{'1' * 64}  other.deb\n{digest} *{name}\n".encode()
    hub.latest = release(assets=assets)
    return hub


@dataclass
class Pip:
    """Records the command and what the wheel contained when pip would have read it."""

    returncode: int = 0
    commands: list[list[str]] = field(default_factory=list)
    contents: list[bytes] = field(default_factory=list)

    def __call__(self, command: list[str], **kwargs: Any) -> Any:
        assert not kwargs.get("shell")
        self.commands.append(command)
        self.contents.append(Path(command[-1]).read_bytes())
        return SimpleNamespace(returncode=self.returncode, stdout="", stderr="boom: no space")


@pytest.fixture(autouse=True)
def empty_cache() -> Iterator[None]:
    updater.clear_cache()
    yield
    updater.clear_cache()


def use_mode(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(updater, "detect_install_mode", lambda: mode)


def install(hub: GitHub, pip: Pip, **kwargs: Any) -> dict[str, Any]:
    return updater.install_update(hub.http(), transport=hub.transport, run=pip, **kwargs)


# -- install mode ---------------------------------------------------------------------------------


@pytest.fixture
def plain_install(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """An installation with no sign of a checkout or a frozen program."""
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(updater, "_package_root", lambda: tmp_path)
    monkeypatch.setattr(
        metadata, "distribution", lambda name: SimpleNamespace(read_text=lambda f: None)
    )
    return tmp_path


def test_a_wheel_install_is_the_default(plain_install: Path) -> None:
    assert updater.detect_install_mode() == "pip_wheel"


@pytest.mark.parametrize("attribute", ["frozen", "_MEIPASS"])
def test_a_frozen_program_is_the_sidecar_even_inside_a_checkout(
    plain_install: Path, monkeypatch: pytest.MonkeyPatch, attribute: str
) -> None:
    (plain_install / ".git").mkdir()
    monkeypatch.setattr(sys, attribute, "unpacked", raising=False)
    assert updater.detect_install_mode() == "frozen_sidecar"


def test_a_git_marker_means_a_source_checkout(plain_install: Path) -> None:
    (plain_install / ".git").write_text("gitdir: elsewhere\n")  # a worktree has a file
    assert updater.detect_install_mode() == "editable_git"


@pytest.mark.parametrize(
    ("direct_url", "mode"),
    [
        ({"url": "file:///src", "dir_info": {"editable": True}}, "editable_git"),
        ({"url": "file:///src", "dir_info": {}}, "pip_wheel"),
        ({"url": "file:///x.whl", "archive_info": {}}, "pip_wheel"),
    ],
)
def test_direct_url_decides_editable(
    plain_install: Path, monkeypatch: pytest.MonkeyPatch, direct_url: dict[str, Any], mode: str
) -> None:
    dist = SimpleNamespace(read_text=lambda f: json.dumps(direct_url))
    monkeypatch.setattr(metadata, "distribution", lambda name: dist)
    assert updater.detect_install_mode() == mode


# -- versions -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("older", "newer"),
    [
        ("0.9.0", "v0.10.0"),  # a string comparison gets this wrong
        ("v1.2.9", "1.2.10"),
        ("1.2", "1.2.1"),
        ("1.0.0-rc.1", "1.0.0"),
        ("1.0.0-alpha", "1.0.0-alpha.1"),
        ("1.0.0-alpha.1", "1.0.0-beta"),
        ("1.0.0-rc.2", "1.0.0-rc.10"),
        ("1.0.0rc2", "1.0.0rc10"),
        ("1.0.0.dev1", "1.0.0a1"),
        ("1.0.0a1", "1.0.0b1"),
        ("1.0.0b1", "v1.0.0-rc1"),
    ],
)
def test_version_order(older: str, newer: str) -> None:
    assert updater.compare_versions(older, newer) == -1
    assert updater.compare_versions(newer, older) == 1


@pytest.mark.parametrize(("a", "b"), [("v1.2.0", "1.2"), ("V2.0.0+build.7", "2.0.0")])
def test_equal_versions(a: str, b: str) -> None:
    assert updater.compare_versions(a, b) == 0


@pytest.mark.parametrize("bad", ["mobile-v1.0.0", "latest", "", "v1.x"])
def test_a_tag_that_is_not_a_version_is_refused(bad: str) -> None:
    with pytest.raises(ConfigError, match="is not a version"):
        updater.compare_versions(bad, "1.0.0")


# -- check ----------------------------------------------------------------------------------------


def test_check_reports_a_newer_release(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub = published()
    status = updater.check_update(hub.http())
    assert status["current_version"] == __version__
    assert status["latest_version"] == "9.0.0"
    assert status["update_available"] is True
    assert status["install_mode"] == "pip_wheel"
    assert status["release_url"].endswith("/tag/v9.0.0")
    assert status["published_at"] == "2026-11-01T00:00:00Z"
    assert status["notes"] == "notes"
    assert {a["name"] for a in status["assets"]} == {host_wheel(), "SHA256SUMS.txt"}
    assert hub.requests == ["https://api.github.com/repos/EquitySI/vth-oss/releases/latest"]


def test_update_checks_and_the_user_agent_name_the_public_core() -> None:
    assert updater.REPOSITORY == "EquitySI/vth-oss"
    assert updater.RELEASES_API == "https://api.github.com/repos/EquitySI/vth-oss/releases"
    assert USER_AGENT.endswith(f"(research; +https://github.com/{updater.REPOSITORY})")


@pytest.mark.parametrize("tag", [f"v{__version__}", "v0.0.1"])
def test_the_same_or_an_older_release_is_no_update(tag: str) -> None:
    assert updater.check_update(GitHub(latest=release(tag)).http())["update_available"] is False


def test_the_answer_is_cached_for_15_minutes_unless_forced() -> None:
    hub = GitHub(latest=release("v9.0.0"))
    now = [1000.0]

    def check(**kwargs: Any) -> str:
        return updater.check_update(hub.http(), clock=lambda: now[0], **kwargs)["latest_version"]

    assert check() == "9.0.0"
    hub.latest = release("v9.1.0")
    now[0] += 15 * 60 - 1
    assert check() == "9.0.0"
    assert len(hub.requests) == 1
    assert check(force=True) == "9.1.0"
    hub.latest = release("v9.2.0")
    now[0] += 15 * 60
    assert check() == "9.2.0"
    assert len(hub.requests) == 3


def test_the_cache_cannot_be_changed_by_a_caller_and_is_per_channel() -> None:
    hub = GitHub(latest=release("v9.0.0"), releases=[release("v10.0.0-rc.1", prerelease=True)])
    updater.check_update(hub.http())["assets"].append({})
    assert updater.check_update(hub.http())["assets"] == []
    assert updater.check_update(hub.http(), include_prerelease=True)["latest_version"] == (
        "10.0.0-rc.1"
    )


def test_the_prerelease_channel_takes_the_highest_version_and_skips_drafts() -> None:
    hub = GitHub(
        releases=[
            release("v9.0.0"),
            release("v9.10.0-rc.1", prerelease=True),
            release("v9.9.0"),
            release("v99.0.0", draft=True),
            release("mobile-v50.0.0"),
        ]
    )
    status = updater.check_update(hub.http(), include_prerelease=True)
    assert status["latest_version"] == "9.10.0-rc.1"
    assert not any(url.endswith("/latest") for url in hub.requests)


@pytest.mark.parametrize("latest", [release("mobile-v2.0.0"), release("v10.0.0-rc.1"), None])
def test_an_unusable_latest_release_falls_back_to_the_list(latest: dict[str, Any] | None) -> None:
    hub = GitHub(latest=latest, releases=[release("v9.0.0"), release("v10.0.0-rc.1")])
    assert updater.check_update(hub.http())["latest_version"] == "9.0.0"


def test_no_published_release_is_a_state_not_an_error() -> None:
    status = updater.check_update(GitHub().http())
    assert status["latest_version"] is None
    assert status["update_available"] is False
    assert status["assets"] == []


def test_a_hidden_repository_is_a_clear_error() -> None:
    with pytest.raises(DataError, match="HTTP 404"):
        updater.check_update(GitHub(releases=None).http())


def test_offline_is_a_clear_error_and_is_not_cached() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    http = Http(transport=httpx.MockTransport(refuse), retries=0)
    with pytest.raises(DataError, match=r"cannot reach api\.github\.com"):
        updater.check_update(http)
    assert updater.check_update(GitHub(latest=release()).http())["latest_version"] == "9.0.0"


@pytest.mark.parametrize("answer", [[], {"message": "rate limited"}])
def test_a_nonsense_answer_is_a_data_error(answer: Any) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=answer))
    with pytest.raises(DataError, match="without a tag name"):
        updater.check_update(Http(transport=transport))


# -- trusted addresses ----------------------------------------------------------------------------


def test_trusted_addresses() -> None:
    assert updater.is_trusted_asset_url(BASE + "a.whl")
    for host in ("objects.githubusercontent.com", "release-assets.githubusercontent.com"):
        assert updater.is_trusted_asset_url(f"https://{host}/x?sig=1", redirected=True)
        # These hosts serve every repository: a release may not name them directly.
        assert not updater.is_trusted_asset_url(f"https://{host}/x?sig=1")


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/EquitySI/vth-oss/releases/download/v1/a.whl",
        "https://github.com/evil/vth-oss/releases/download/v1/a.whl",
        "https://github.com/EquitySI/vth-oss-evil/releases/download/v1/a.whl",
        "https://github.com/EquitySI/vth-oss/raw/main/a.whl",
        "https://github.com/EquitySI/vth-oss/releases/download/../../../../evil/a.whl",
        "https://github.com/EquitySI/vth-oss/releases/download/%2e%2e/%2E%2E/a.whl",
        "https://github.com.evil.example/EquitySI/vth-oss/releases/download/v1/a.whl",
        "https://github.com@evil.example/EquitySI/vth-oss/releases/download/v1/a.whl",
        "https://user:pw@github.com/EquitySI/vth-oss/releases/download/v1/a.whl",
        "https://github.com:8443/EquitySI/vth-oss/releases/download/v1/a.whl",
        "https://evil.example\\@github.com/EquitySI/vth-oss/releases/download/v1/a.whl",
        "https://objects.githubusercontent.com.evil.example/x",
        "https://raw.githubusercontent.com/evil/repo/main/a.whl",
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_untrusted_addresses(url: str) -> None:
    assert not updater.is_trusted_asset_url(url)
    assert not updater.is_trusted_asset_url(url, redirected=True)


@pytest.mark.parametrize("bad_asset", ["wheel", "SHA256SUMS.txt"])
def test_an_untrusted_asset_address_is_rejected_before_any_download(
    monkeypatch: pytest.MonkeyPatch, bad_asset: str
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    assert hub.latest is not None
    name = host_wheel() if bad_asset == "wheel" else bad_asset
    for asset in hub.latest["assets"]:
        if asset["name"] == name:
            asset["browser_download_url"] = "https://evil.example/" + name
    with pytest.raises(ConfigError, match="untrusted address"):
        install(hub, pip)
    assert pip.commands == []
    assert all(url.startswith("https://api.github.com/") for url in hub.requests)


@pytest.mark.parametrize(
    "target",
    ["https://evil.example/x.whl", "http://objects.githubusercontent.com/x.whl"],
)
def test_an_untrusted_redirect_is_never_requested(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    hub.redirects[BASE + host_wheel()] = target + "?sig=secret"
    with pytest.raises(ConfigError, match="untrusted address") as caught:
        install(hub, pip)
    assert "secret" not in str(caught.value)
    assert pip.commands == []
    assert not any(url.startswith(target) for url in hub.requests)


def test_a_redirect_loop_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub = published()
    hub.redirects[CDN + "wheel?sig=secret"] = CDN + "wheel?sig=secret"
    with pytest.raises(DataError, match="too many times"):
        install(hub, Pip())


# -- install --------------------------------------------------------------------------------------


def test_a_wheel_install_downloads_verifies_and_runs_pip(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    steps: list[tuple[str, float]] = []
    result = install(
        hub, pip, progress=lambda stage, percent, label: steps.append((stage, percent))
    )
    assert result == {
        "updated": True,
        "version": "9.0.0",
        "restart_required": True,
        "install_mode": "pip_wheel",
        "message": "Installed 9.0.0. Restart pbt to use it. SHA256 verified.",
    }
    (command,) = pip.commands
    assert command[:5] == [sys.executable, "-m", "pip", "install", "--upgrade"]
    assert len(command) == 6
    assert Path(command[5]).name == host_wheel()
    assert pip.contents == [WHEEL_BYTES]
    assert not Path(command[5]).exists()  # the temporary folder is removed
    stages = [stage for stage, _ in steps]
    assert list(dict.fromkeys(stages)) == [
        "checking",
        "downloading",
        "verifying",
        "installing",
        "done",
    ]
    percents = [percent for _, percent in steps]
    assert percents == sorted(percents)


def assert_nothing_installed(hub: GitHub, pip: Pip, error: Exception) -> None:
    assert pip.commands == []
    assert "sig=" not in str(error)
    assert "nothing was installed" in str(error)
    assert not any(url.startswith(CDN) for url in hub.requests)  # the wheel was not fetched


def test_a_release_without_checksums_is_refused_before_any_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(sums=None), Pip()
    with pytest.raises(DataError, match=r"has no SHA256SUMS\.txt") as caught:
        install(hub, pip)
    assert_nothing_installed(hub, pip, caught.value)
    assert all(url.startswith("https://api.github.com/") for url in hub.requests)
    assert "release page" in str(caught.value)


def test_a_forced_reinstall_without_checksums_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    name = host_wheel(__version__)
    hub = GitHub(latest=release(f"v{__version__}", assets={name: BASE + name}))
    hub.files[BASE + name] = WHEEL_BYTES
    pip = Pip()
    with pytest.raises(DataError, match=r"has no SHA256SUMS\.txt"):
        install(hub, pip, force=True)
    assert pip.commands == []
    assert all(url.startswith("https://api.github.com/") for url in hub.requests)


@pytest.mark.parametrize(
    "listing",
    [
        b"",
        f"{'1' * 64}  other.deb\n".encode(),
        f"SHA256 ({host_wheel()}) = {hashlib.sha256(WHEEL_BYTES).hexdigest()}\n".encode(),
        f"{hashlib.sha256(WHEEL_BYTES).hexdigest()}  {host_wheel()}".encode()[:40],
    ],
    ids=["empty", "other-files-only", "bsd-format", "truncated"],
)
def test_checksums_without_the_wheel_are_refused_before_the_wheel_download(
    monkeypatch: pytest.MonkeyPatch, listing: bytes
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    hub.files[BASE + "SHA256SUMS.txt"] = listing
    with pytest.raises(DataError, match="has no entry for") as caught:
        install(hub, pip)
    assert_nothing_installed(hub, pip, caught.value)


@pytest.mark.parametrize("good_first", [True, False])
def test_conflicting_lines_for_the_wheel_are_refused(
    monkeypatch: pytest.MonkeyPatch, good_first: bool
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    good = f"{hashlib.sha256(WHEEL_BYTES).hexdigest()}  {host_wheel()}\n"
    bad = f"{'0' * 64}  ./{host_wheel()}\n"
    hub.files[BASE + "SHA256SUMS.txt"] = (good + bad if good_first else bad + good).encode()
    with pytest.raises(DataError, match="different digests") as caught:
        install(hub, pip)
    assert_nothing_installed(hub, pip, caught.value)


def test_a_repeated_identical_line_still_installs(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    digest = hashlib.sha256(WHEEL_BYTES).hexdigest()
    hub.files[BASE + "SHA256SUMS.txt"] = (
        f"{digest}  {host_wheel()}\n{digest.upper()} *{host_wheel()}\r\n".encode()
    )
    assert install(hub, pip)["updated"] is True
    assert pip.contents == [WHEEL_BYTES]


def test_two_checksum_assets_are_refused_before_any_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    assert hub.latest is not None
    hub.latest["assets"].append(
        {"name": "SHA256SUMS.txt", "browser_download_url": BASE + "x/SHA256SUMS.txt", "size": 1}
    )
    with pytest.raises(DataError, match=r"more than one SHA256SUMS\.txt") as caught:
        install(hub, pip)
    assert_nothing_installed(hub, pip, caught.value)
    assert all(url.startswith("https://api.github.com/") for url in hub.requests)


@pytest.mark.parametrize(
    ("listing", "message"),
    [
        (None, "checksum mismatch"),
        (b"", "no entry"),
        (("0" * 64 + "  another.whl\n").encode(), "no entry"),
    ],
)
def test_a_bad_checksum_stops_before_pip(
    monkeypatch: pytest.MonkeyPatch, listing: bytes | None, message: str
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(sums="wrong"), Pip()
    if listing is not None:
        hub.files[BASE + "SHA256SUMS.txt"] = listing
    with pytest.raises(DataError, match=message):
        install(hub, pip)
    assert pip.commands == []


def test_a_listed_but_missing_checksum_file_stops_before_pip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = published(), Pip()
    del hub.files[BASE + "SHA256SUMS.txt"]
    with pytest.raises(DataError, match="answered 404"):
        install(hub, pip)
    assert pip.commands == []


def test_an_oversized_download_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    monkeypatch.setattr(updater, "MAX_WHEEL_BYTES", 10)
    pip = Pip()
    with pytest.raises(DataError, match="larger than"):
        install(published(), pip)
    assert pip.commands == []


@pytest.mark.parametrize(
    "name",
    [
        "vector_trading-9.0.0-cp311-abi3-plan9_mips.whl",
        "vector_trading-8.0.0-cp311-abi3-" + host_wheel().rsplit("-", 1)[1],  # another version
        "../" + host_wheel(),
        "evil-9.0.0-py3-none-any.whl",
    ],
)
def test_a_release_without_a_fitting_wheel_is_an_error(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub, pip = GitHub(latest=release(assets={name: BASE + "a.whl"})), Pip()
    with pytest.raises(DataError, match="no wheel"):
        install(hub, pip)
    assert pip.commands == []


@pytest.mark.parametrize(
    ("system", "machine", "libc", "tag", "fits"),
    [
        ("linux", "x86_64", "glibc", "manylinux_2_34_x86_64", True),
        ("linux", "x86_64", "glibc", "manylinux_2_34_aarch64", False),
        ("linux", "x86_64", "", "manylinux_2_34_x86_64", False),
        ("linux", "x86_64", "", "musllinux_1_2_x86_64", True),
        ("darwin", "arm64", "", "macosx_11_0_arm64", True),
        ("darwin", "arm64", "", "macosx_10_12_x86_64", False),
        ("darwin", "x86_64", "", "macosx_10_12_x86_64", True),
        ("win32", "AMD64", "", "win_amd64", True),
        ("win32", "AMD64", "", "manylinux_2_34_x86_64", False),
    ],
)
def test_wheel_platform_tags(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, libc: str, tag: str, fits: bool
) -> None:
    monkeypatch.setattr(
        updater, "sys", SimpleNamespace(platform=system, version_info=sys.version_info)
    )
    monkeypatch.setattr(
        updater,
        "platform",
        SimpleNamespace(machine=lambda: machine, libc_ver=lambda: (libc, "2.39")),
    )
    assert updater._wheel_fits(f"vector_trading-9.0.0-cp311-abi3-{tag}.whl") is fits


@pytest.mark.parametrize("tags", ["cp399-abi3", "cp27-cp27", "py3-none"])
def test_a_wheel_for_another_python_does_not_fit(tags: str) -> None:
    platform_tag = host_wheel().rsplit("-", 1)[1]
    assert not updater._wheel_fits(f"vector_trading-9.0.0-{tags}-{platform_tag}")


def test_up_to_date_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    pip = Pip()
    result = install(GitHub(latest=release(f"v{__version__}")), pip)
    assert result["updated"] is False
    assert result["restart_required"] is False
    assert "Already up to date" in result["message"]
    assert pip.commands == []


def test_force_reinstalls_the_current_version(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    name = host_wheel(__version__)
    sums = f"{hashlib.sha256(WHEEL_BYTES).hexdigest()}  {name}\n".encode()
    assets = {name: BASE + name, "SHA256SUMS.txt": BASE + "SHA256SUMS.txt"}
    hub = GitHub(latest=release(f"v{__version__}", assets=assets))
    hub.files[BASE + name] = WHEEL_BYTES
    hub.files[BASE + "SHA256SUMS.txt"] = sums
    pip = Pip()
    assert install(hub, pip, force=True)["updated"] is True
    assert pip.commands[0][5:7] == ["--force-reinstall", "--no-deps"]


def test_a_pip_failure_is_reported_and_the_next_update_can_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    with pytest.raises(DataError, match="pip failed with exit code 1: boom"):
        install(published(), Pip(returncode=1))
    assert install(published(), Pip())["updated"] is True


def test_a_second_concurrent_update_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    refused: list[str] = []

    def during_pip(command: list[str], **kwargs: Any) -> Any:
        with pytest.raises(ConfigError, match="already running") as caught:
            install(published(), Pip())
        refused.append(str(caught.value))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    hub = published()
    updater.install_update(hub.http(), transport=hub.transport, run=during_pip)
    assert len(refused) == 1


def test_cancel_stops_before_pip(monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")

    class Cancel:
        def check(self) -> None:
            raise CancelledError("cancelled")

    hub, pip = published(), Pip()
    with pytest.raises(CancelledError):
        install(hub, pip, cancel=Cancel())
    assert pip.commands == []


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("frozen_sidecar", "Desktop app updates are handled natively by the Desktop updater."),
        ("editable_git", "Source checkout detected: run git pull and make install."),
    ],
)
def test_a_sidecar_and_a_checkout_are_never_modified(
    monkeypatch: pytest.MonkeyPatch, mode: str, message: str
) -> None:
    use_mode(monkeypatch, mode)
    hub, pip = published(), Pip()
    result = install(hub, pip, force=True, include_prerelease=True)
    assert result == {
        "updated": False,
        "version": __version__,
        "restart_required": False,
        "install_mode": mode,
        "message": message,
    }
    assert hub.requests == []
    assert pip.commands == []


# -- CLI ------------------------------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """``pbt`` in process, with GitHub replaced by ``cli.hub``."""
    hub = published()
    monkeypatch.setattr(updater, "Http", lambda **kwargs: hub.http())
    monkeypatch.setattr(
        updater,
        "_asset_client",
        lambda transport: httpx.Client(transport=hub.transport, follow_redirects=False),
    )

    def run(*args: str) -> Any:
        return CliRunner().invoke(cli_app, [*args, "--home", str(tmp_path)])

    run.hub = hub  # type: ignore[attr-defined]
    return run


def test_cli_check_prints_text_and_json(cli: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    text = cli("update", "check")
    assert text.exit_code == 0, text.output
    assert "9.0.0" in text.stdout
    assert "{" not in text.stdout
    out = cli("update", "check", "--force", "--json")
    envelope = json.loads(out.stdout)
    assert envelope["schema"] == "vt.update.check.v1"
    assert envelope["data"]["update_available"] is True


def test_cli_check_passes_the_prerelease_flag(cli: Any) -> None:
    cli.hub.releases = [release("v10.0.0-rc.1", prerelease=True)]
    out = cli("update", "check", "--prerelease", "--json")
    assert json.loads(out.stdout)["data"]["latest_version"] == "10.0.0-rc.1"


def test_cli_check_offline_has_no_traceback(cli: Any) -> None:
    cli.hub.latest = None
    cli.hub.releases = None
    out = cli("update", "check", "--json")
    assert out.exit_code == 1
    assert json.loads(out.stdout)["error"]["code"] == "DATA_ERROR"
    assert "Traceback" not in out.output


def test_cli_install_streams_the_steps(cli: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "pip_wheel")
    pip = Pip()
    real = updater.install_update
    monkeypatch.setattr(updater, "install_update", lambda *a, **kw: real(*a, **kw, run=pip))
    out = cli("update", "install", "--ndjson")
    assert out.exit_code == 0, out.output
    events = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    assert events[0] == {"event": "start", "command": "update install"}
    stages = [e["stage"] for e in events if e["event"] == "progress"]
    assert list(dict.fromkeys(stages)) == [
        "checking",
        "downloading",
        "verifying",
        "installing",
        "done",
    ]
    assert events[-1]["event"] == "result"
    assert events[-1]["schema"] == "vt.update.install.v1"
    assert events[-1]["data"]["restart_required"] is True
    assert len(pip.commands) == 1


def test_cli_install_refuses_an_unverifiable_release(
    cli: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    pip = Pip()
    real = updater.install_update
    monkeypatch.setattr(updater, "install_update", lambda *a, **kw: real(*a, **kw, run=pip))
    assert cli.hub.latest is not None
    cli.hub.latest["assets"] = [a for a in cli.hub.latest["assets"] if a["name"].endswith(".whl")]
    out = cli("update", "install", "--force", "--ndjson")
    assert out.exit_code == 1, out.output
    last = json.loads(out.stdout.splitlines()[-1])
    assert last["event"] == "error"
    assert last["error"]["code"] == "DATA_ERROR"
    assert "has no SHA256SUMS.txt" in last["error"]["message"]
    assert "sig=" not in out.output
    assert pip.commands == []


def test_cli_install_guides_a_checkout(cli: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    use_mode(monkeypatch, "editable_git")
    out = cli("update", "install")
    assert out.exit_code == 0, out.output
    assert out.stdout.strip() == "Source checkout detected: run git pull and make install."
    assert cli.hub.requests == []


# -- HTTP -----------------------------------------------------------------------------------------


@pytest.fixture
def hub() -> GitHub:
    return published()


@pytest.fixture
def client(hub: GitHub, tmp_path: Path) -> Iterator[TestClient]:
    application = create_app(
        load_settings({"VT_HOME": str(tmp_path)}),
        web_dist=tmp_path / "no_ui",
        http_factory=hub.http,
        scheduler=False,
    )
    with TestClient(application) as running:
        yield running


def finished_job(client: TestClient, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + 30
    while time.monotonic() < end:
        job: dict[str, Any] = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_get_update_status_and_its_cache(client: TestClient, hub: GitHub) -> None:
    body = client.get("/api/v1/system/update").json()
    assert body["latest_version"] == "9.0.0"
    assert body["update_available"] is True
    client.get("/api/v1/system/update")
    assert len(hub.requests) == 1
    client.get("/api/v1/system/update", params={"force": "true"})
    assert len(hub.requests) == 2
    hub.releases = [release("v10.0.0-rc.1", prerelease=True)]
    body = client.get("/api/v1/system/update", params={"prerelease": "true"}).json()
    assert body["latest_version"] == "10.0.0-rc.1"


def test_get_update_status_offline_is_the_api_error_shape(client: TestClient, hub: GitHub) -> None:
    hub.latest = None
    hub.releases = None
    answer = client.get("/api/v1/system/update")
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "DataError"


def test_post_install_runs_a_tracked_job_with_progress(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, hub: GitHub
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    pip = Pip()
    real = updater.install_update
    monkeypatch.setattr(
        updater,
        "install_update",
        lambda *a, **kw: real(*a, **kw, run=pip, transport=hub.transport),
    )
    started = client.post("/api/v1/system/update/install", json={})
    assert started.status_code == 202, started.text
    job = finished_job(client, started.json()["job_id"])
    assert job["state"] == "succeeded", job
    assert job["kind"] == "update"
    assert job["result"]["restart_required"] is True
    events = client.get(f"/api/v1/jobs/{job['id']}/events").text
    for stage in ("checking", "downloading", "verifying", "installing", "done"):
        assert f'"phase": "{stage}"' in events
    assert len(pip.commands) == 1


def test_post_install_reports_a_failed_job(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, hub: GitHub
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    hub.latest = None
    hub.releases = None
    started = client.post("/api/v1/system/update/install", json={"force": True})
    job = finished_job(client, started.json()["job_id"])
    assert job["state"] == "failed"
    assert job["error"]["kind"] == "DataError"


def test_post_install_fails_the_job_for_an_unverifiable_release(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, hub: GitHub
) -> None:
    use_mode(monkeypatch, "pip_wheel")
    pip = Pip()
    real = updater.install_update
    monkeypatch.setattr(
        updater,
        "install_update",
        lambda *a, **kw: real(*a, **kw, run=pip, transport=hub.transport),
    )
    assert hub.latest is not None
    hub.latest["assets"] = [a for a in hub.latest["assets"] if a["name"].endswith(".whl")]
    started = client.post("/api/v1/system/update/install", json={})
    job = finished_job(client, started.json()["job_id"])
    assert job["state"] == "failed", job
    assert job["error"]["kind"] == "DataError"
    assert "has no SHA256SUMS.txt" in job["error"]["message"]
    assert "sig=" not in json.dumps(job)
    assert pip.commands == []


def test_post_install_needs_a_json_body(client: TestClient) -> None:
    # A bodyless POST is what another web page can send without a CORS preflight.
    assert client.post("/api/v1/system/update/install").status_code == 422


def test_the_routes_are_documented(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert "get" in paths["/api/v1/system/update"]
    assert "post" in paths["/api/v1/system/update/install"]
