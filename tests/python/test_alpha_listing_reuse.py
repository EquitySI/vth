"""The alpha listing reuses a settled discovery and loads again when anything it read changed
(issue #481). Every listing must equal what loading every file again gives."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.errors import AlphaOutputError
from vector_trading.host import import_check, listing, registry, surface
from vector_trading.host.evaluate import evaluate
from vector_trading.server.app import create_app
from vector_trading.services import alphas as alpha_service
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.ta import clear_custom

REPO = Path(__file__).resolve().parents[2]

GOOD = """from vector_trading import register_alpha


@register_alpha(name="good", description="first")
def good(df, window: int = 5):
    return df
"""

FENCED = """import os

os.environ["VT_LISTING_MARKER"] = "ran"
"""

OPERATOR_THEN_RAISE = """from vector_trading import ta


@ta.register_ta("ts_edge")
def ts_edge(x):
    return x


raise ValueError("boom")
"""

TWIN = """from vector_trading import register_alpha


@register_alpha(name="good")
def twin(df):
    return df
"""

CRLF = GOOD.replace('"good"', '"crlf"').replace("def good", "def crlf").replace("\n", "\r\n")

#: A custom operator keeps state between loads: the next file sees how often it was called.
COUNTER = """from vector_trading import ta

if "ts_count" not in ta.CUSTOM:
    calls = [0]

    @ta.register_ta("ts_count")
    def ts_count(x):
        calls[0] += 1
        return calls[0]
"""

LATE = """from vector_trading import register_alpha, ta

if ta.ts_count(0) > 3:
    raise ValueError("the fourth load fails")


@register_alpha(name="late")
def late(df):
    return df
"""


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    registry.clear()
    clear_custom()
    os.environ.pop("VT_LISTING_MARKER", None)
    yield
    registry.clear()
    clear_custom()
    os.environ.pop("VT_LISTING_MARKER", None)


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The file names :func:`listing.rediscover` loads, in order."""
    seen: list[str] = []
    real = registry._register

    def spy(path: Path, source: str, unsafe_imports: bool) -> list[registry.AlphaSpec]:
        seen.append(path.name)
        return real(path, source, unsafe_imports)

    monkeypatch.setattr(registry, "_register", spy)
    return seen


def _settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _home(tmp_path: Path, files: dict[str, str | bytes]) -> Settings:
    alphas = tmp_path / "alphas"
    alphas.mkdir(exist_ok=True)
    for name, text in files.items():
        if isinstance(text, bytes):
            (alphas / name).write_bytes(text)
        else:
            (alphas / name).write_bytes(text.encode("utf-8"))
    return _settings(tmp_path)


def _settled(settings: Settings, loads: list[str]) -> None:
    """List until a call loads nothing (the third call)."""
    for _ in range(3):
        alpha_service.list_all(settings)
    loads.clear()
    alpha_service.list_all(settings)
    assert loads == []


# -- the same listing as loading every file again -----------------------------------------------

LISTINGS = r"""
import json, sys
from vector_trading.host import listing, registry
from vector_trading.services import alphas
from vector_trading.services.settings import load_settings

home, mode = sys.argv[1], sys.argv[2]
if mode == "main":
    listing.rediscover = lambda directory: registry.discover_alphas(directory)
loaded = []
real = registry._register
def spy(path, source, unsafe_imports):
    loaded.append(path.name)
    return real(path, source, unsafe_imports)
registry._register = spy
settings = load_settings({"VT_HOME": home}).ensure()
calls = []
for _ in range(6):
    loaded.clear()
    calls.append({"rows": alphas.list_all(settings), "loaded": list(loaded)})
print(json.dumps(calls, sort_keys=True, default=repr))
"""


def _listings(home: Path, mode: str) -> list[dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["HOME"] = str(home)
    done = subprocess.run(
        [sys.executable, "-c", LISTINGS, str(home), mode],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=env,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return list(json.loads(done.stdout))


MIXED: dict[str, str | bytes] = {
    "a_good.py": GOOD,
    "b_fenced.py": FENCED,
    "c_twin.py": TWIN,
    "d_crlf.py": CRLF,
    "e_latin.py": "# caf\xe9\n".encode("latin-1"),
}


def test_six_listings_equal_loading_every_file_and_the_fourth_loads_nothing(
    tmp_path: Path,
) -> None:
    _home(tmp_path, MIXED)
    main = _listings(tmp_path, "main")
    reuse = _listings(tmp_path, "reuse")
    assert [c["rows"] for c in reuse] == [c["rows"] for c in main]
    assert [len(c["loaded"]) for c in reuse] == [4, 4, 0, 0, 0, 0]
    errors = {r["file"]: r["error"] for r in reuse[0]["rows"] if r["error"]}
    assert set(errors) == {"b_fenced.py", "c_twin.py", "e_latin.py"}


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"a.py": GOOD, "b.py": OPERATOR_THEN_RAISE}, id="operator-then-raise"),
        pytest.param({"a_counter.py": COUNTER, "b_late.py": LATE}, id="operator-keeps-state"),
    ],
)
def test_with_a_custom_operator_every_listing_loads_and_equals_loading_every_file(
    tmp_path: Path, files: dict[str, str | bytes]
) -> None:
    _home(tmp_path, files)
    main = _listings(tmp_path, "main")
    reuse = _listings(tmp_path, "reuse")
    assert [c["rows"] for c in reuse] == [c["rows"] for c in main]
    assert all(c["loaded"] for c in reuse)


def test_the_operator_that_keeps_state_changes_the_listing_on_the_fourth_call(
    tmp_path: Path,
) -> None:
    _home(tmp_path, {"a_counter.py": COUNTER, "b_late.py": LATE})
    rows = [c["rows"] for c in _listings(tmp_path, "reuse")]
    assert rows[1] == rows[2] and rows[3] != rows[2]
    assert any(r["error"] and "fourth load" in r["error"] for r in rows[3])


def test_a_crlf_file_has_the_source_hash_that_load_file_gives(tmp_path: Path) -> None:
    settings = _home(tmp_path, {"crlf.py": CRLF})
    listed = {r["name"]: r["source_hash"] for r in alpha_service.list_all(settings)}
    registry.clear()
    loaded = registry.load_file(settings.alphas_dir / "crlf.py")
    assert listed == {"crlf": loaded[0].source_hash}


def test_a_file_that_fails_the_check_never_runs(tmp_path: Path, loads: list[str]) -> None:
    settings = _home(tmp_path, {"good.py": GOOD, "fenced.py": FENCED})
    for _ in range(5):
        rows = alpha_service.list_all(settings)
        assert "import of 'os'" in next(r["error"] for r in rows if r["file"] == "fenced.py")
    assert "VT_LISTING_MARKER" not in os.environ
    assert loads.count("fenced.py") == 2


# -- each change makes the next listing load again ----------------------------------------------


def _edit_same_size_and_mtime(settings: Settings) -> None:
    path = settings.alphas_dir / "good.py"
    stat = path.stat()
    path.write_text(GOOD.replace("first", "fresh"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size


def _evaluate_none() -> None:
    with pytest.raises(AlphaOutputError):
        evaluate(registry.get_alpha("good"), None)


CHANGES = {
    "edit with the same size and mtime": _edit_same_size_and_mtime,
    "new file": lambda s: (s.alphas_dir / "other.py").write_text(GOOD.replace('"good"', '"other"')),
    "deleted file": lambda s: (s.alphas_dir / "extra.py").unlink(),
    "renamed file": lambda s: (s.alphas_dir / "extra.py").rename(s.alphas_dir / "moved.py"),
    "an alpha registered": lambda s: registry.ALPHAS.__setitem__("zz", registry.ALPHAS["good"]),
    "a custom operator": lambda s: registry._custom().__setitem__("ts_zz", len),
    "a ta attribute": lambda s: setattr(registry.ta, "ts_sma", registry.ta.ts_sma.__call__),
    "the check function": lambda s: setattr(
        registry, "check_imports", lambda *a, **k: import_check.check_imports(*a, **k)
    ),
    "the allowed imports": lambda s: setattr(
        import_check, "ALLOWED_IMPORTS", frozenset(list(import_check.ALLOWED_IMPORTS))
    ),
    "the alpha surface": lambda s: setattr(
        surface, "ALPHA_SURFACE", frozenset(list(surface.ALPHA_SURFACE))
    ),
    "evaluate": lambda s: _evaluate_none(),
    "a bound alpha": lambda s: registry.get_alpha("good").bind()(None),
    "load_source": lambda s: registry.load_source(GOOD.replace('"good"', '"src"')),
    "fresh": lambda s: registry.fresh(registry.get_alpha("good")),
    "registry.clear": lambda s: registry.clear(),
}


@pytest.mark.parametrize("change", list(CHANGES), ids=list(CHANGES))
def test_a_change_makes_the_next_listing_load_again(
    tmp_path: Path, loads: list[str], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    extra = GOOD.replace('"good"', '"extra"').replace("def good", "def extra")
    settings = _home(tmp_path, {"good.py": GOOD, "extra.py": extra})
    monkeypatch.setattr(registry, "check_imports", registry.check_imports)
    monkeypatch.setattr(import_check, "ALLOWED_IMPORTS", import_check.ALLOWED_IMPORTS)
    monkeypatch.setattr(surface, "ALPHA_SURFACE", surface.ALPHA_SURFACE)
    monkeypatch.setattr(registry.ta, "ts_sma", registry.ta.ts_sma)
    _settled(settings, loads)
    CHANGES[change](settings)
    rows = alpha_service.list_all(settings)
    assert loads, f"{change}: the listing was reused"
    with monkeypatch.context() as main:
        main.setattr(listing, "rediscover", registry.discover_alphas)
        assert rows == alpha_service.list_all(settings)


def test_a_file_that_cannot_be_read_makes_every_listing_load(
    tmp_path: Path, loads: list[str]
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    settings = _home(tmp_path, {"good.py": GOOD, "locked.py": GOOD.replace('"good"', '"lk"')})
    (settings.alphas_dir / "locked.py").chmod(0)
    try:
        for _ in range(4):
            rows = alpha_service.list_all(settings)
        assert "Permission denied" in next(r["error"] for r in rows if r["file"] == "locked.py")
        loads.clear()
        alpha_service.list_all(settings)
        assert "good.py" in loads
        assert listing._LISTINGS == {}
    finally:
        (settings.alphas_dir / "locked.py").chmod(0o644)


def test_alpha_code_on_another_thread_during_a_load_keeps_nothing(
    tmp_path: Path, loads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _home(tmp_path, {"good.py": GOOD})
    spy = registry._register

    def with_other_thread(path: Path, source: str, unsafe: bool) -> list[registry.AlphaSpec]:
        other = threading.Thread(target=registry._alpha_code_ran)
        other.start()
        other.join()
        return spy(path, source, unsafe)

    monkeypatch.setattr(registry, "_register", with_other_thread)
    for _ in range(4):
        alpha_service.list_all(settings)
    assert listing._LISTINGS == {}
    assert loads == ["good.py"] * 4


def test_a_listing_from_alpha_code_returns_without_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _home(tmp_path, {"good.py": GOOD})
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.py").write_text(GOOD.replace('"good"', '"x"').replace("def good", "def x"))
    real = registry._register
    nested: list[dict[str, str]] = []
    scope: dict[str, Any] = {"__name__": "_alpha_probe", "listing": listing, "other": other}
    exec("def call():\n    return listing.rediscover(other)\n", scope)  # noqa: S102

    def from_alpha(path: Path, source: str, unsafe: bool) -> list[registry.AlphaSpec]:
        if path.name == "good.py":
            nested.append(scope["call"]())
        return real(path, source, unsafe)

    monkeypatch.setattr(registry, "_register", from_alpha)
    worker = threading.Thread(target=alpha_service.list_all, args=(settings,), daemon=True)
    worker.start()
    worker.join(10)
    assert not worker.is_alive(), "the listing waited on itself"
    assert nested == [{}]
    assert str(other.resolve()) not in listing._LISTINGS


# -- through the API ----------------------------------------------------------------------------

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}

MOMENTUM = """from vector_trading import register_alpha, ta


@register_alpha(name="mom", description="trend")
def mom(df, lookback: int = 10):
    return (df["close"] > ta.ts_sma(df["close"], lookback)) * 1.0
"""


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = _home(tmp_path, {"mom.py": MOMENTUM, "fenced.py": FENCED})
    with TestClient(create_app(settings, web_dist=tmp_path / "no_ui")) as c:
        c.headers.update(HEADERS)
        yield c


def _wait_job(client: TestClient, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + 60
    while time.monotonic() < end:
        job: dict[str, Any] = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_the_route_returns_the_same_body_five_times(client: TestClient) -> None:
    bodies = [client.get("/api/v1/alphas") for _ in range(5)]
    assert all(b.status_code == 200 for b in bodies)
    assert all(b.json() == bodies[0].json() for b in bodies)
    assert {r["name"] for r in bodies[0].json()} == {"mom", "fenced"}


def test_a_save_and_an_edit_on_disk_show_in_the_next_listing(
    client: TestClient, tmp_path: Path, loads: list[str]
) -> None:
    for _ in range(3):
        client.get("/api/v1/alphas")
    saved = client.put(
        "/api/v1/alphas/mom/source", json={"source": MOMENTUM.replace("trend", "saved")}
    )
    assert saved.status_code == 200, saved.text
    rows = {r["name"]: r for r in client.get("/api/v1/alphas").json()}
    assert rows["mom"]["description"] == "saved"
    for _ in range(3):
        client.get("/api/v1/alphas")
    path = tmp_path / "alphas" / "mom.py"
    stat = path.stat()
    path.write_text(MOMENTUM.replace("trend", "disks"))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    loads.clear()
    rows = {r["name"]: r for r in client.get("/api/v1/alphas").json()}
    assert rows["mom"]["description"] == "disks"
    assert "mom.py" in loads


def test_a_backtest_through_the_api_makes_the_next_listing_load(
    client: TestClient, tmp_path: Path, loads: list[str]
) -> None:
    data_service.generate_sample(_settings(tmp_path), "sample", symbols=4, bars_per_symbol=400)
    for _ in range(3):
        client.get("/api/v1/alphas")
    loads.clear()
    client.get("/api/v1/alphas")
    assert loads == []
    started = client.post("/api/v1/backtests", json={"alpha": "mom", "dataset": "sample"})
    assert started.status_code == 202, started.text
    assert _wait_job(client, started.json()["job_id"])["state"] == "succeeded"
    loads.clear()
    client.get("/api/v1/alphas")
    assert "mom.py" in loads
