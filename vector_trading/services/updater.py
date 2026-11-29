"""Version check and self-update from the GitHub releases of this project.

Owns three things: how this copy was installed (:func:`detect_install_mode`), whether a newer
release exists (:func:`check_update`, cached in memory for 15 minutes) and, for a wheel
installation only, downloading and installing it (:func:`install_update`). A source checkout and
the frozen desktop sidecar are never modified. A download starts at a release-asset URL of the
project's own repository and may be redirected only to GitHub's asset hosts. A wheel is installed
only when the release's ``SHA256SUMS.txt`` names it and its SHA256 matches; a release without that
file is refused before any download. pip is given the downloaded file, never a URL.
"""

from __future__ import annotations

import copy
import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

import httpx

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.sources.base import USER_AGENT, Http, NotFound
from vector_trading.version import __version__

__all__ = [
    "check_update",
    "clear_cache",
    "compare_versions",
    "detect_install_mode",
    "install_update",
    "is_trusted_asset_url",
]

REPOSITORY = "EquitySI/vector-trading"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases"
DISTRIBUTION = "vector-trading"
CHECKSUMS_NAME = "SHA256SUMS.txt"
CACHE_TTL_SECONDS = 15 * 60.0

#: The only path under ``github.com`` a download may start at.
ASSET_PATH_PREFIX = f"/{REPOSITORY}/releases/download/"
#: Where GitHub redirects a release download. These hosts serve every repository, so they are
#: accepted only as a redirect target, never as the URL a release names.
CDN_HOSTS = frozenset({"objects.githubusercontent.com", "release-assets.githubusercontent.com"})
MAX_REDIRECTS = 5
MAX_WHEEL_BYTES = 500 * 1024 * 1024
MAX_CHECKSUMS_BYTES = 1024 * 1024
PIP_TIMEOUT_SECONDS = 900.0

FROZEN_MESSAGE = "Desktop app updates are handled natively by the Desktop updater."
EDITABLE_MESSAGE = "Source checkout detected: run git pull and make install."

_VERSION = re.compile(
    r"^[vV]?(?P<core>\d+(?:\.\d+)*)"
    r"(?:(?:-|\.(?=dev)|(?=a|b|rc|dev))(?P<pre>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z.-]+)?$"
)
_WHEEL_NAME = re.compile(
    r"^vector_trading-[A-Za-z0-9_.+]+(?:-\d[A-Za-z0-9_.]*)?"
    r"-(?P<python>[a-z0-9_.]+)-(?P<abi>[a-z0-9_.]+)-(?P<platform>[A-Za-z0-9_.]+)\.whl$"
)
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")

Progress = Callable[[str, float, str], None]
Version = tuple[tuple[int, ...], tuple[str, ...]]
Precedence = tuple[tuple[int, ...], bool, tuple[tuple[int, int, str], ...]]

_cache: dict[bool, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()
_install_lock = threading.Lock()


# -- install mode ---------------------------------------------------------------------------------


def detect_install_mode() -> str:
    """``"frozen_sidecar"``, ``"editable_git"`` or ``"pip_wheel"``."""
    if getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"):
        return "frozen_sidecar"
    if _is_editable_distribution() or (_package_root() / ".git").exists():
        return "editable_git"
    return "pip_wheel"


def _package_root() -> Path:
    """The directory that holds the ``vector_trading`` package."""
    return Path(__file__).resolve().parents[2]


def _is_editable_distribution() -> bool:
    try:
        text = metadata.distribution(DISTRIBUTION).read_text("direct_url.json")
        document = json.loads(text) if text else {}
    except (metadata.PackageNotFoundError, OSError, ValueError):
        return False
    info = document.get("dir_info") if isinstance(document, dict) else None
    return isinstance(info, dict) and info.get("editable") is True


# -- versions -------------------------------------------------------------------------------------


def _parse_version(text: str) -> Version | None:
    """``(numbers, pre-release identifiers)``, or ``None`` when ``text`` is not a version.

    Accepts SemVer (``v1.2.3-rc.1+build``) and the pre-release spelling of a Python package
    (``1.2.3rc1``). A tag such as ``mobile-v1.0.0`` is not a version of this package.
    """
    found = _VERSION.match(text.strip())
    if found is None:
        return None
    numbers = [int(part) for part in found["core"].split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    pre = tuple(re.findall(r"\d+|[A-Za-z-]+", found["pre"] or ""))
    return tuple(numbers), pre


def _pre_key(part: str) -> tuple[int, int, str]:
    """SemVer precedence of one identifier: numbers sort before words. ``dev`` is first."""
    if part.isdigit():
        return 1, int(part), ""
    return (0, 0, "") if part.lower() == "dev" else (2, 0, part.lower())


def _precedence(version: Version) -> Precedence:
    """A sort key: a final release is newer than each of its pre-releases."""
    numbers, pre = version
    return numbers, not pre, tuple(_pre_key(part) for part in pre)


def compare_versions(left: str, right: str) -> int:
    """-1, 0 or 1 as version ``left`` is older than, equal to or newer than ``right``."""
    a, b = _parse_version(left), _parse_version(right)
    if a is None or b is None:
        bad = left if a is None else right
        raise ConfigError(f"'{bad}' is not a version. Use MAJOR.MINOR.PATCH, such as v1.2.3.")
    x, y = _precedence(a), _precedence(b)
    return (x > y) - (x < y)


# -- check ----------------------------------------------------------------------------------------


def clear_cache() -> None:
    """Forget the cached release (tests, and after an installation)."""
    with _cache_lock:
        _cache.clear()


def check_update(
    http: Http | None = None,
    *,
    force: bool = False,
    include_prerelease: bool = False,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Compare this version with the newest published release.

    The answer is cached for 15 minutes unless ``force``. With no published release,
    ``latest_version`` is ``None``. ``http`` stays open: it belongs to the caller.

    Raises:
        DataError: GitHub cannot be reached, refuses the request or answers nonsense.
    """
    with _cache_lock:
        hit = _cache.get(include_prerelease)
        if not force and hit is not None and clock() - hit[0] < CACHE_TTL_SECONDS:
            return copy.deepcopy(hit[1])
    client = http or Http(retries=2)
    try:
        release = _newest_release(client, include_prerelease)
    finally:
        if http is None:
            client.close()
    status = _status(release)
    with _cache_lock:
        _cache[include_prerelease] = (clock(), status)
    return copy.deepcopy(status)


def _newest_release(http: Http, include_prerelease: bool) -> dict[str, Any] | None:
    if not include_prerelease:
        try:
            latest = http.get_json(f"{RELEASES_API}/latest")
        except NotFound:
            latest = None  # no stable release, or the repository is not visible: see the list
        if latest is not None and _is_candidate(latest, False):
            return dict(latest)
    # "latest" can be a release of another product of this repository (a ``mobile-v*`` tag),
    # so the list decides by version number.
    try:
        releases = http.get_json(RELEASES_API, {"per_page": 100})
    except NotFound as exc:
        raise DataError(
            f"GitHub shows no releases for {REPOSITORY} (HTTP 404). "
            "The repository is private or unavailable; ask its owner for the release files."
        ) from exc
    if not isinstance(releases, list):
        raise DataError("GitHub returned an unexpected list of releases. Retry later.")
    found: list[dict[str, Any]] = [r for r in releases if _is_candidate(r, include_prerelease)]
    if not found:
        return None
    newest: dict[str, Any] = max(found, key=_release_precedence)
    return newest


def _release_precedence(release: dict[str, Any]) -> Precedence:
    # Only candidates are ranked, so the tag parses; the empty version would rank last.
    return _precedence(_parse_version(release["tag_name"]) or ((), ()))


def _is_candidate(release: Any, include_prerelease: bool) -> bool:
    if not isinstance(release, dict) or not isinstance(release.get("tag_name"), str):
        raise DataError("GitHub returned a release without a tag name. Retry later.")
    version = _parse_version(release["tag_name"])
    if version is None or release.get("draft"):
        return False
    return include_prerelease or not (release.get("prerelease") or version[1])


def _status(release: dict[str, Any] | None) -> dict[str, Any]:
    latest = None if release is None else re.sub(r"^[vV]", "", release["tag_name"].strip())
    release = release or {}
    assets = [
        {
            "name": str(a["name"]),
            "url": str(a["browser_download_url"]),
            "size": int(a.get("size") or 0),
        }
        for a in release.get("assets") or []
        if isinstance(a, dict) and a.get("name") and a.get("browser_download_url")
    ]
    return {
        "current_version": __version__,
        "latest_version": latest,
        "update_available": latest is not None and compare_versions(latest, __version__) > 0,
        "install_mode": detect_install_mode(),
        "release_url": release.get("html_url"),
        "published_at": release.get("published_at"),
        "notes": release.get("body") or "",
        "assets": assets,
    }


# -- download -------------------------------------------------------------------------------------


def _parse_https(url: str) -> httpx.URL | None:
    """``url`` when it is plain HTTPS: default port, no credentials, no path tricks."""
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError, ValueError):
        return None
    if parsed.scheme != "https" or parsed.userinfo or parsed.port is not None or "\\" in url:
        return None
    if any(segment in (".", "..") for segment in parsed.path.split("/")):
        return None
    return parsed


def is_trusted_asset_url(url: str, *, redirected: bool = False) -> bool:
    """Whether a download may use ``url``. ``redirected`` also allows GitHub's asset hosts."""
    parsed = _parse_https(url)
    if parsed is None:
        return False
    if parsed.host == "github.com":
        return parsed.path.startswith(ASSET_PATH_PREFIX)
    return redirected and parsed.host in CDN_HOSTS


def _untrusted(url: str) -> ConfigError:
    # The query of a CDN URL is a temporary access signature: leave it out of the message.
    shown = url.split("?", 1)[0][:200]
    return ConfigError(
        f"refusing to download from an untrusted address: {shown}. "
        f"Only release assets of {REPOSITORY} on GitHub are accepted."
    )


def _asset_client(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(
        transport=transport,
        timeout=httpx.Timeout(60.0, connect=10.0),
        headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"},
        follow_redirects=False,  # every hop is validated before it is requested
    )


def _download(
    client: httpx.Client,
    url: str,
    target: Path,
    limit: int,
    cancel: Any,
    on_bytes: Callable[[int, int], None] | None = None,
) -> str:
    """Save ``url`` to ``target`` and return the SHA256 of what was written."""
    redirected = False
    for _ in range(MAX_REDIRECTS + 1):
        if not is_trusted_asset_url(url, redirected=redirected):
            raise _untrusted(url)
        try:
            with client.stream("GET", url) as response:
                if response.is_redirect:
                    url = str(response.url.join(response.headers.get("Location", "")))
                    redirected = True
                    continue
                if response.status_code != 200:
                    raise DataError(
                        f"the download of {target.name} answered "
                        f"{response.status_code}. Retry later."
                    )
                total = int(response.headers.get("Content-Length") or 0)
                digest = hashlib.sha256()
                size = 0
                with target.open("wb") as out:
                    for block in response.iter_bytes(1 << 16):
                        if cancel is not None:
                            cancel.check()
                        size += len(block)
                        if size > limit:
                            raise DataError(
                                f"{target.name} is larger than {limit} bytes; download stopped."
                            )
                        digest.update(block)
                        out.write(block)
                        if on_bytes is not None:
                            on_bytes(size, total)
                return digest.hexdigest()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise DataError(
                f"the download of {target.name} failed ({type(exc).__name__}). "
                "Check the network and retry."
            ) from exc
    raise DataError(f"the download of {target.name} was redirected too many times. Retry later.")


def _expected_sha256(text: str, name: str) -> str:
    """The digest of ``name`` in a ``sha256sum`` listing; no entry or two digests is an error."""
    found = set()
    for line in text.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) != 2 or not _SHA256.match(parts[0]):
            continue
        if parts[1].strip().removeprefix("*").removeprefix("./") == name:
            found.add(parts[0].lower())
    if len(found) > 1:
        raise DataError(
            f"{CHECKSUMS_NAME} lists {name} with different digests, so it cannot be verified; "
            "nothing was installed. Report it to the maintainers of the release."
        )
    if not found:
        raise DataError(
            f"{CHECKSUMS_NAME} has no entry for {name}, so it cannot be verified; "
            "nothing was installed. Report it to the maintainers of the release."
        )
    return found.pop()


# -- wheel selection ------------------------------------------------------------------------------


def _wheel_fits(name: str) -> bool:
    """Whether this interpreter and machine can run the wheel (pip checks again)."""
    found = _WHEEL_NAME.match(name)
    if found is None:
        return False
    major, minor = sys.version_info[:2]
    python = re.match(r"^cp(\d)(\d+)$", found["python"])
    if python is None or int(python[1]) != major:
        return False
    stable_abi = found["abi"] == "abi3" and int(python[2]) <= minor
    if not stable_abi and (int(python[2]) != minor or found["abi"] != found["python"]):
        return False
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    tags = found["platform"].split(".")
    if sys.platform.startswith("linux"):
        libc = "manylinux" if platform.libc_ver()[0] == "glibc" else "musllinux"
        return any(tag.startswith((libc, "linux_")) and tag.endswith(f"_{machine}") for tag in tags)
    if sys.platform == "darwin":
        arches = ("universal2", "arm64" if machine == "aarch64" else machine)
        return any(tag.startswith("macosx_") and tag.endswith(arches) for tag in tags)
    if sys.platform == "win32":
        return {"x86_64": "win_amd64", "aarch64": "win_arm64"}.get(machine, "win32") in tags
    return False


def _select_wheel(assets: list[dict[str, Any]], version: str) -> dict[str, Any]:
    for asset in assets:
        name = asset["name"]
        if _wheel_fits(name) and _parse_version(name.split("-")[1]) == _parse_version(version):
            return asset
    raise DataError(
        f"release {version} has no wheel for Python {platform.python_version()} on "
        f"{sys.platform}/{platform.machine()}. See the release page for other downloads."
    )


# -- install --------------------------------------------------------------------------------------


def _outcome(updated: bool, version: str, mode: str, message: str) -> dict[str, Any]:
    return {
        "updated": updated,
        "version": version,
        "restart_required": updated,
        "install_mode": mode,
        "message": message,
    }


def install_update(
    http: Http | None = None,
    *,
    force: bool = False,
    include_prerelease: bool = False,
    progress: Progress | None = None,
    cancel: Any = None,
    transport: httpx.BaseTransport | None = None,
    run: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Download and install the newest release into this interpreter (wheel installations only).

    ``progress(stage, percent, label)`` reports ``checking``, ``downloading``, ``verifying``,
    ``installing`` and ``done``. ``force`` asks GitHub again and reinstalls the newest release
    even when it is not newer; it never overrides the install-mode guards. ``cancel`` stops the
    work up to the start of pip, which is not interrupted.

    Raises:
        ConfigError: an untrusted address, an unusable asset name or a second concurrent update.
        DataError: no matching wheel, a failed download, a wrong checksum or a pip failure.
    """
    mode = detect_install_mode()
    if mode == "frozen_sidecar":
        return _outcome(False, __version__, mode, FROZEN_MESSAGE)
    if mode == "editable_git":
        return _outcome(False, __version__, mode, EDITABLE_MESSAGE)
    if not _install_lock.acquire(blocking=False):
        raise ConfigError("an update is already running. Wait for it to finish.")
    try:
        report = progress or (lambda stage, percent, label: None)
        report("checking", 5.0, "looking for the newest release")
        status = check_update(http, force=force, include_prerelease=include_prerelease)
        latest = status["latest_version"]
        if latest is None or not (status["update_available"] or force):
            report("done", 100.0, "nothing to install")
            return _outcome(False, __version__, mode, f"Already up to date ({__version__}).")
        result = _install_release(status["assets"], latest, report, cancel, transport, run)
        clear_cache()
        report("done", 100.0, f"installed {latest}")
        return _outcome(True, latest, mode, result)
    finally:
        _install_lock.release()


def _install_release(
    assets: list[dict[str, Any]],
    version: str,
    report: Progress,
    cancel: Any,
    transport: httpx.BaseTransport | None,
    run: Callable[..., Any],
) -> str:
    """Download, verify and pip-install the wheel of ``version``; returns the final message.

    Nothing is installed unless ``SHA256SUMS.txt`` of the release names the wheel with the digest
    of the downloaded file. The listing is read before the wheel is downloaded.
    """
    wheel = _select_wheel(assets, version)
    sums = _checksums_asset(assets, version, wheel["name"])
    for asset in (wheel, sums):  # reject a bad address before any request
        if not is_trusted_asset_url(asset["url"]):
            raise _untrusted(asset["url"])

    def on_bytes(size: int, total: int) -> None:
        share = min(size / total, 1.0) if total else 0.0
        report("downloading", 10.0 + 55.0 * share, wheel["name"])

    with tempfile.TemporaryDirectory(prefix="vt-update-") as folder, _asset_client(transport) as c:
        # The name matched _WHEEL_NAME, which has no path separator.
        path = Path(folder) / wheel["name"]
        listing = Path(folder) / CHECKSUMS_NAME
        report("downloading", 10.0, CHECKSUMS_NAME)
        _download(c, sums["url"], listing, MAX_CHECKSUMS_BYTES, cancel)
        expected = _expected_sha256(listing.read_text(errors="replace"), wheel["name"])
        report("downloading", 10.0, wheel["name"])
        actual = _download(c, wheel["url"], path, MAX_WHEEL_BYTES, cancel, on_bytes)
        report("verifying", 70.0, "checking the download")
        if actual != expected:
            raise DataError(
                f"checksum mismatch for {wheel['name']}: expected {expected}, got {actual}. "
                "Nothing was installed; retry the download."
            )
        if cancel is not None:
            cancel.check()
        report("installing", 80.0, f"pip install {wheel['name']}")
        _pip_install(path, reinstall=compare_versions(version, __version__) == 0, run=run)
    return f"Installed {version}. Restart pbt to use it. SHA256 verified."


def _checksums_asset(assets: list[dict[str, Any]], version: str, wheel: str) -> dict[str, Any]:
    """The one ``SHA256SUMS.txt`` of the release; none or several is an error."""
    found = [a for a in assets if a["name"] == CHECKSUMS_NAME]
    if len(found) > 1:
        raise DataError(
            f"release {version} has more than one {CHECKSUMS_NAME}, so {wheel} cannot be "
            "verified; nothing was installed. Report it to the maintainers of the release."
        )
    if not found:
        raise DataError(
            f"release {version} has no {CHECKSUMS_NAME}, so {wheel} cannot be verified; "
            "nothing was installed. Wait for a release that publishes it, or download the wheel "
            "from the release page, check it yourself and install it with pip."
        )
    return found[0]


def _pip_install(wheel: Path, *, reinstall: bool, run: Callable[..., Any]) -> None:
    command = [sys.executable, "-m", "pip", "install", "--upgrade"]
    if reinstall:  # pip skips a wheel whose version is already installed
        command += ["--force-reinstall", "--no-deps"]
    command.append(str(wheel))
    try:
        done = run(
            command, capture_output=True, text=True, timeout=PIP_TIMEOUT_SECONDS, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise DataError(
            f"pip did not finish in {PIP_TIMEOUT_SECONDS:.0f} s. Check the network and retry."
        ) from exc
    except OSError as exc:
        raise DataError(f"cannot start pip with {sys.executable}: {exc}.") from exc
    if done.returncode != 0:
        tail = "\n".join((done.stderr or done.stdout or "").strip().splitlines()[-5:])
        raise DataError(
            f"pip failed with exit code {done.returncode}: {tail}\n"
            f"Install the release with the tool that installed {DISTRIBUTION}."
        )
