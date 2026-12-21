"""Version check and self-update from the GitHub releases of this project.

Owns three things: how this copy was installed (:func:`detect_install_mode`), whether a newer
release exists (:func:`check_update`, cached in memory for 15 minutes) and, for a wheel
installation only, downloading and installing it (:func:`install_update`). A source checkout and
the frozen desktop sidecar are never modified. A download starts at a release-asset URL of the
project's own repository and may be redirected only to GitHub's asset hosts. With no pinned
release key an install is refused before any request; otherwise nothing is installed unless a pinned
key signed the release's ``SHA256SUMS.txt`` for this version and the wheel and the lock match it
(``release_trust``). pip gets one file written here, with every file named by hash. An older release
is never installed, and a new process checks the installed version after pip.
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
from vector_trading.product import PUBLIC_REPOSITORY as REPOSITORY
from vector_trading.services import release_keys, release_trust
from vector_trading.services.release_trust import MAX_LOCK_BYTES, MAX_SIGNATURE_BYTES
from vector_trading.services.sources.http import RELEASE_CHECK_HOSTS, USER_AGENT, Http, NotFound
from vector_trading.version import __version__

__all__ = [
    "check_update",
    "clear_cache",
    "compare_versions",
    "detect_install_mode",
    "install_update",
    "is_trusted_asset_url",
]

RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases"
DISTRIBUTION = "vector-trading"
CHECKSUMS_NAME = release_trust.CHECKSUMS_NAME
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
NO_KEY_MESSAGE = (
    "this build of vth has no release signing key, so it cannot check who published a release; "
    'nothing was downloaded. Install a release by hand: see "Verify a release" in the security '
    "policy of the repository."
)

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
    client = (http or Http(retries=2)).bound("updater", RELEASE_CHECK_HOSTS, 0.0)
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
    found = release_trust.listed_digests(text).get(name, set())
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
    ``installing`` and ``done``. ``force`` asks GitHub again and reinstalls the newest release when
    it is this version; an older release is never installed, and ``force`` never overrides the
    install-mode guards. ``cancel`` stops the work up to the start of pip, which is not interrupted.

    Raises:
        ConfigError: an untrusted address, an unusable asset name or a second concurrent update.
        DataError: no key, an older release, no wheel, a failed download, check or pip run.
    """
    mode = detect_install_mode()
    if mode == "frozen_sidecar":
        return _outcome(False, __version__, mode, FROZEN_MESSAGE)
    if mode == "editable_git":
        return _outcome(False, __version__, mode, EDITABLE_MESSAGE)
    if not release_keys.RELEASE_KEYS:  # read at call time: the tests pin their own keys
        raise DataError(NO_KEY_MESSAGE)
    if not _install_lock.acquire(blocking=False):
        raise ConfigError("an update is already running. Wait for it to finish.")
    try:
        report = progress or (lambda stage, percent, label: None)
        report("checking", 5.0, "looking for the newest release")
        status = check_update(http, force=force, include_prerelease=include_prerelease)
        latest = status["latest_version"]
        if latest is not None and compare_versions(latest, __version__) < 0:
            raise DataError(
                f"the newest release {latest} is older than this version {__version__}; vth never "
                "installs an older version. Nothing was installed."
            )
        if latest is None or not (status["update_available"] or force):
            report("done", 100.0, "nothing to install")
            return _outcome(False, __version__, mode, f"Already up to date ({__version__}).")
        try:
            result = _install_release(status["assets"], latest, report, cancel, transport, run)
        except release_trust.UntrustedRelease as exc:
            raise DataError(
                f"{exc} Nothing was installed. Report it to the maintainers of the release."
            ) from exc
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
    """Check the signature, then the lock, then the wheel, then pip-install; returns the message."""
    lock_name, signature_name = release_trust.LOCK_NAME, release_trust.SIGNATURE_NAME
    wheel = _select_wheel(assets, version)
    sums, signature, lock = (
        _one_asset(assets, version, name, wheel["name"])
        for name in (CHECKSUMS_NAME, signature_name, lock_name)
    )
    for asset in (wheel, sums, signature, lock):  # reject a bad address before any request
        if not is_trusted_asset_url(asset["url"]):
            raise _untrusted(asset["url"])

    def on_bytes(size: int, total: int) -> None:
        share = min(size / total, 1.0) if total else 0.0
        report("downloading", 15.0 + 50.0 * share, wheel["name"])

    with tempfile.TemporaryDirectory(prefix="vt-update-") as folder, _asset_client(transport) as c:
        root = Path(folder)
        path = root / wheel["name"]  # the name matched _WHEEL_NAME, which has no path separator
        report("downloading", 10.0, CHECKSUMS_NAME)
        _download(c, sums["url"], root / CHECKSUMS_NAME, MAX_CHECKSUMS_BYTES, cancel)
        _download(c, signature["url"], root / signature_name, MAX_SIGNATURE_BYTES, cancel)
        report("downloading", 12.0, "checking the release signature")
        listing = (root / CHECKSUMS_NAME).read_bytes()
        key_id = release_trust.verify_checksums(
            listing, (root / signature_name).read_bytes(), version, release_keys.RELEASE_KEYS
        )
        text = listing.decode("utf-8", errors="replace")
        expected, expected_lock = (_expected_sha256(text, n) for n in (wheel["name"], lock_name))
        report("downloading", 14.0, lock_name)
        actual = _download(c, lock["url"], root / lock_name, MAX_LOCK_BYTES, cancel)
        _same_digest(lock_name, expected_lock, actual)
        pins = release_trust.parse_lock((root / lock_name).read_text("utf-8", errors="replace"))
        report("downloading", 15.0, wheel["name"])
        actual = _download(c, wheel["url"], path, MAX_WHEEL_BYTES, cancel, on_bytes)
        report("verifying", 70.0, "checking the download")
        _same_digest(wheel["name"], expected, actual)
        requirements = root / "requirements.txt"
        requirements.write_text(release_trust.render_requirements(pins, path, actual, DISTRIBUTION))
        if cancel is not None:
            cancel.check()
        report("installing", 80.0, f"pip install {wheel['name']} and {len(pins)} pinned files")
        _pip_install(requirements, reinstall=compare_versions(version, __version__) == 0, run=run)
        report("installing", 95.0, "checking the installed version")
        _check_installed(version, root, run)
    return (
        f"Installed {version}. Restart vth to use it. Signed by release key {key_id}; the wheel "
        "and every dependency matched their SHA256."
    )


def _same_digest(name: str, expected: str, actual: str) -> None:
    if actual != expected:
        raise DataError(
            f"checksum mismatch for {name}: expected {expected}, got {actual}. "
            "Nothing was installed; retry the download."
        )


def _one_asset(assets: list[dict[str, Any]], version: str, name: str, wheel: str) -> dict[str, Any]:
    """The one asset ``name`` of the release; none or several is an error."""
    found = [a for a in assets if a["name"] == name]
    if len(found) > 1:
        raise DataError(
            f"release {version} has more than one {name}, so {wheel} cannot be "
            "verified; nothing was installed. Report it to the maintainers of the release."
        )
    if not found:
        raise DataError(
            f"release {version} has no {name}, so {wheel} cannot be verified; "
            "nothing was installed. Wait for a release that publishes it, or download the wheel "
            "from the release page, check it yourself and install it with pip."
        )
    return found[0]


def _run(run: Callable[..., Any], command: list[str], timeout: float, what: str) -> Any:
    try:
        return run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise DataError(
            f"{what} did not finish in {timeout:.0f} s. Check the network and retry."
        ) from exc
    except OSError as exc:
        raise DataError(f"cannot start {what} with {sys.executable}: {exc}.") from exc


def _pip_install(requirements: Path, *, reinstall: bool, run: Callable[..., Any]) -> None:
    command = release_trust.pip_install_command(sys.executable, requirements, reinstall=reinstall)
    done = _run(run, command, PIP_TIMEOUT_SECONDS, "pip")
    if done.returncode != 0:
        tail = "\n".join((done.stderr or done.stdout or "").strip().splitlines()[-5:])
        raise DataError(
            f"pip failed with exit code {done.returncode}: {tail}\n"
            "pip may have installed part of the pinned files; run `vth update install` again, "
            "which installs the same files. If vth no longer starts, install the release by hand "
            '(security policy, "Verify a release").'
        )


def _check_installed(version: str, folder: Path, run: Callable[..., Any]) -> None:
    """Ask a new process its version, in ``folder``: ``-c`` imports from the working folder."""
    command = [sys.executable, "-c", release_trust.INSTALLED_VERSION_CODE]
    done = _run(lambda c, **kw: run(c, cwd=folder, **kw), command, 60.0, "the version check")
    found = (done.stdout or "").strip()[:80] if done.returncode == 0 else ""
    if _parse_version(found) is None or _parse_version(found) != _parse_version(version):
        raise DataError(
            f"pip reported success, but this Python ({sys.executable}) still runs "
            f"{DISTRIBUTION} {found or 'unknown'}, not {version}. A pip target, prefix or user "
            "setting (see `python -m pip config list`) sends installs elsewhere; remove it and run "
            "`vth update install` again."
        )
