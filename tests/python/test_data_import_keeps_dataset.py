"""A failing ``data import`` leaves the dataset of the same id as it was (issue 466).

The import is checked in a temporary file next to the dataset and put in place only when the
loader accepts it, so the old file keeps its bytes, fingerprint and listing whether the import
fails on its content, its size, its name, a write or an interrupt. This holds for a person's own
path import, standard input, the gateway and the upload route.
"""

from __future__ import annotations

import base64
import errno
import hashlib
import io
import json
import os
import resource
import stat
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data, data_cache, data_read
from vector_trading.services.settings import Settings

pytestmark = pytest.mark.integration

VTH = str(Path(sys.executable).parent / "vth")
REFUSED = "cannot name a file here"
JUNK = b"this is not a panel file"
START = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
MINUTE = timedelta(minutes=1)

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, so it is a person's own local call (the
# ``local`` helper of tests/cli/test_data_validate.py). Its stdout and stderr stay apart.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def settings(home: Path) -> Settings:
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=1,
    ).ensure()  # fmt: skip


def _panel(bars: int, price: float = 100.0) -> pl.DataFrame:
    rows: dict[str, list[Any]] = {k: [] for k in data.REQUIRED}
    for i in range(bars):
        for j, symbol in enumerate(("AAA", "BBB")):
            close = price + i + j
            rows["datetime"].append(START + MINUTE * i)
            rows["symbol"].append(symbol)
            rows["open"].append(close)
            rows["high"].append(close + 1)
            rows["low"].append(close - 1)
            rows["close"].append(close)
            rows["volume"].append(1000.0)
    return pl.DataFrame(rows)


def _bytes(frame: pl.DataFrame, suffix: str) -> bytes:
    buffer = io.BytesIO()
    if suffix == ".parquet":
        frame.write_parquet(buffer)
    else:
        frame.write_csv(buffer)
    return buffer.getvalue()


GOOD = {s: _bytes(_panel(30), s) for s in (".parquet", ".csv")}
OTHER = {s: _bytes(_panel(40, 200.0), s) for s in (".parquet", ".csv")}
NOT_PANEL = {s: _bytes(_panel(30).drop("volume"), s) for s in (".parquet", ".csv")}


def _env(home: Path) -> dict[str, str]:
    environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    environ["HOME"] = str(home)
    return environ


def _vth(
    home: Path, *args: str, stdin: str | None = None, **kw: Any
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [VTH, *args, "--home", str(home)], input=stdin, capture_output=True, text=True,
        env=_env(home), timeout=600, stdin=None if stdin is not None else subprocess.DEVNULL, **kw,
    )  # fmt: skip


def _local(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """``vth`` typed by a person on a real pseudo-terminal."""
    return subprocess.run(
        [sys.executable, "-c", TERMINAL, VTH, *args, "--home", str(home)], capture_output=True,
        text=True, env=_env(home), stdin=subprocess.DEVNULL, timeout=600,
    )  # fmt: skip


def _files(home: Path) -> dict[str, bytes]:
    """Every file in the data directory (a leftover temporary would show here)."""
    paths = sorted((home / "data").iterdir())
    kept = [p for p in paths if p.is_file() and not p.name.startswith("vt.sqlite")]
    return {p.name: p.read_bytes() for p in kept}


#: What lies beside the dataset ``keep``: the marker of the home and the dataset's sidecar.
BESIDE = [".dataset-v2.json", "keep.meta.json"]


def _names(settings: Settings) -> list[str]:
    """Every name in the data directory but the folder of the writer locks."""
    return sorted(p.name for p in settings.data_dir.iterdir() if p.name != ".lock")


def _beside(home: Path) -> dict[str, bytes]:
    return {name: (home / "data" / name).read_bytes() for name in BESIDE}


def _show(home: Path, dataset_id: str = "keep") -> dict[str, Any]:
    done = _vth(home, "data", "show", dataset_id, "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    out: dict[str, Any] = json.loads(done.stdout)["data"]
    return out


def _sha(content: bytes) -> str:
    return "vt1:" + hashlib.sha256(content).hexdigest()


def _keep(home: Path, suffix: str = ".parquet") -> tuple[dict[str, bytes], dict[str, Any]]:
    """A good dataset ``keep`` imported by stdin; its files and what ``data show`` reports."""
    content = GOOD[suffix]
    text = base64.b64encode(content).decode() if suffix == ".parquet" else content.decode()
    packed = ("--base64",) if suffix == ".parquet" else ()
    done = _vth(
        home, "data", "import", "-", "--id", "keep", "--filename", f"k{suffix}", *packed,
        stdin=text,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    shown = _show(home)
    assert shown["fingerprint"] == _sha(content)
    return _files(home), shown


def _unchanged(home: Path, before: tuple[dict[str, bytes], dict[str, Any]]) -> None:
    files, shown = before
    assert _files(home) == files
    assert _show(home) == shown
    listed = json.loads(_vth(home, "data", "list", "--json").stdout)["data"]
    assert "keep" in json.dumps(listed)


# ---- the issue's functional test: path (a person's terminal) and stdin, real vth -------------


@pytest.mark.parametrize("suffix", [".parquet", ".csv"])
def test_a_bad_file_by_path_keeps_the_dataset(home: Path, suffix: str) -> None:
    before = _keep(home, suffix)
    bad = home / f"bad{suffix}"
    bad.write_bytes(JUNK if suffix == ".parquet" else NOT_PANEL[suffix])
    done = _local(home, "data", "import", str(bad), "--id", "keep", "--json")
    assert done.returncode != 0
    error = json.loads(done.stdout)["error"]
    assert REFUSED not in error["message"]  # it reached the file, not the caller check
    assert error["code"] == "DATA_ERROR", error
    assert ".tmp" not in error["message"]
    _unchanged(home, before)


@pytest.mark.parametrize("suffix", [".parquet", ".csv"])
def test_a_bad_file_by_stdin_keeps_the_dataset(home: Path, suffix: str) -> None:
    before = _keep(home, suffix)
    argv: tuple[str, ...] = ()
    text = NOT_PANEL[".csv"].decode()
    if suffix == ".parquet":
        argv, text = ("--base64",), base64.b64encode(JUNK).decode()
    done = _vth(
        home, "data", "import", "-", "--id", "keep", "--filename", f"b{suffix}", *argv, "--json",
        stdin=text,
    )  # fmt: skip
    assert done.returncode != 0
    assert json.loads(done.stdout)["error"]["code"] == "DATA_ERROR"
    _unchanged(home, before)


def test_the_error_names_the_dataset_file_not_a_temporary(home: Path) -> None:
    before = _keep(home)
    done = _vth(
        home, "data", "import", "-", "--id", "keep", "--filename", "b.parquet", "--base64",
        "--json", stdin=base64.b64encode(JUNK).decode(),
    )  # fmt: skip
    message = json.loads(done.stdout)["error"]["message"]
    assert message.startswith("cannot read keep.parquet: ")
    _unchanged(home, before)


def test_a_write_that_fails_part_way_keeps_the_dataset(home: Path) -> None:
    """A file size limit stops the write of a valid, larger panel half way (as a full disk
    does); the old dataset keeps its bytes."""
    before = _keep(home)
    big = _bytes(_panel(3000), ".parquet")
    limit = len(GOOD[".parquet"]) * 2
    assert len(big) > limit

    def cap() -> None:
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    done = _vth(
        home, "data", "import", "-", "--id", "keep", "--filename", "b.parquet", "--base64",
        "--json", stdin=base64.b64encode(big).decode(), preexec_fn=cap,
    )  # fmt: skip
    assert done.returncode != 0, done.stdout
    _unchanged(home, before)


# ---- the gateway and the upload route -------------------------------------------------------


def test_the_gateway_keeps_the_dataset(home: Path, settings: Settings) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    before = _keep(home)
    argv = ["data", "import", "-", "--id", "keep", "--filename", "x.parquet", "--base64"]
    shared = runner.Shared(settings)
    out = runner.run_in_process(
        root_command(), [*argv, "--json"], shared=shared, stdin=base64.b64encode(JUNK).decode()
    )
    assert out["ok"] is False and out["error"]["code"] == "DATA_ERROR", out
    _unchanged(home, before)


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    with TestClient(create_app(settings, scheduler=False)) as test_client:
        test_client.headers.update({"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"})
        yield test_client


def _upload(client: Any, name: str, content: bytes) -> Any:
    return client.post(
        "/api/v1/datasets/upload", data={"dataset_id": "keep"},
        files={"file": (name, content, "application/octet-stream")},
    )  # fmt: skip


@pytest.mark.parametrize(
    ("name", "content"),
    [("x.parquet", JUNK), ("x.parquet", NOT_PANEL[".parquet"]), ("x.csv", NOT_PANEL[".csv"])],
)
def test_the_upload_route_keeps_the_dataset(
    home: Path, client: Any, name: str, content: bytes
) -> None:
    before = _keep(home)
    answer = _upload(client, name, content)
    assert answer.status_code == 422, answer.text
    _unchanged(home, before)
    assert client.get("/api/v1/datasets/keep").json()["fingerprint"] == before[1]["fingerprint"]


def test_the_upload_route_still_replaces_with_a_good_file(home: Path, client: Any) -> None:
    _keep(home)
    answer = _upload(client, "x.parquet", OTHER[".parquet"])
    assert answer.status_code == 201, answer.text
    assert answer.json()["fingerprint"] == _sha(OTHER[".parquet"])
    assert _files(home) == {"keep.parquet": OTHER[".parquet"], **_beside(home)}


# ---- every failure of the service, both suffixes --------------------------------------------


def _seed(settings: Settings, suffix: str) -> dict[str, bytes]:
    data.save_upload(settings, "keep", f"k{suffix}", GOOD[suffix])
    return _files(settings.home)


FAILURES = [
    pytest.param("x.parquet", JUNK, DataError, id="bad-parquet"),
    pytest.param("x.csv", JUNK + b"\n1,2\n", DataError, id="bad-csv"),
    pytest.param("x.parquet", NOT_PANEL[".parquet"], DataError, id="not-a-panel-parquet"),
    pytest.param("x.csv", NOT_PANEL[".csv"], DataError, id="not-a-panel-csv"),
    pytest.param("x.txt", GOOD[".csv"], DataError, id="wrong-suffix"),
    pytest.param("x.parquet", b"0" * 1_000_001, DataError, id="too-large"),
]


@pytest.mark.parametrize("existing", [".parquet", ".csv"])
@pytest.mark.parametrize(("name", "content", "error"), FAILURES)
def test_every_failure_keeps_the_dataset(
    settings: Settings, existing: str, name: str, content: bytes, error: type[Exception]
) -> None:
    before = _seed(settings, existing)
    info = data.dataset_info(settings, "keep")
    with pytest.raises(error):
        data.save_upload(settings, "keep", name, content)
    assert _files(settings.home) == before
    assert data.dataset_info(settings, "keep") == info


def test_a_bad_id_writes_nothing(settings: Settings) -> None:
    before = _seed(settings, ".parquet")
    with pytest.raises(ConfigError):
        data.save_upload(settings, "../keep", "x.parquet", GOOD[".parquet"])
    assert _files(settings.home) == before


def test_the_size_limit_and_its_message_are_unchanged(settings: Settings) -> None:
    with pytest.raises(DataError, match=r"^the file is larger than 1 MB\.$"):
        data.save_upload(settings, "keep", "x.csv", b"x" * 1_000_001)
    assert _files(settings.home) == {}


@pytest.mark.parametrize("raised", [KeyboardInterrupt, SystemExit, MemoryError])
def test_an_interrupt_during_the_check_keeps_the_dataset(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, raised: type[BaseException]
) -> None:
    before = _seed(settings, ".parquet")

    def stop(*args: Any, **kwargs: Any) -> Any:
        raise raised()

    monkeypatch.setattr(data, "to_panel", stop)
    with pytest.raises(raised):
        data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    assert _files(settings.home) == before


@pytest.mark.parametrize(
    ("owner", "name"), [(os, "replace"), (data_read, "fingerprint_file"), (data_read, "_utc_ns")]
)
def test_a_failure_before_the_file_is_in_place_keeps_the_dataset(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, owner: Any, name: str
) -> None:
    """The replace itself, or the facts of the new file, fails (a full disk, a bug)."""
    before = _seed(settings, ".parquet")
    calls = [0]
    real = getattr(owner, name)

    def full(*args: Any, **kwargs: Any) -> Any:
        calls[0] += 1
        if name == "_utc_ns" and calls[0] == 1:  # the check's own call; the facts' call fails
            return real(*args, **kwargs)
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(owner, name, full)
    with pytest.raises(OSError, match="No space left"):
        data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    monkeypatch.undo()
    assert _files(settings.home) == before


# ---- the temporary: never seen, never left, the very bytes installed ------------------------


def test_the_temporary_is_never_listed_read_or_cached(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(settings, ".parquet")
    seen: list[Any] = []
    check = data.to_panel

    def watch(frame: pl.DataFrame, *args: Any, **kwargs: Any) -> Any:
        if seen:  # the panel cache's own call below
            return check(frame, *args, **kwargs)
        assert len(_names(settings)) == 4  # BESIDE, the dataset, the temporary
        seen.append([d["id"] for d in data.list_datasets(settings)])
        seen.append(data.dataset_info(settings, "keep")["fingerprint"])
        data.load_panel(settings, "keep")
        seen.append([str(p) for p in data_cache.files() if p.parent == settings.data_dir])
        return check(frame, *args, **kwargs)

    monkeypatch.setattr(data, "to_panel", watch)
    data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    keep = str(settings.data_dir / "keep.parquet")
    assert seen == [["keep"], _sha(GOOD[".parquet"]), [keep]]
    assert _files(settings.home) == {"keep.parquet": OTHER[".parquet"], **_beside(settings.home)}


def test_success_installs_the_checked_bytes_and_clears_the_cache(settings: Settings) -> None:
    _seed(settings, ".parquet")
    assert len(data.load_panel(settings, "keep")) == 60
    info = data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    assert info == data.dataset_info(settings, "keep")
    assert info["fingerprint"] == _sha(OTHER[".parquet"]) and info["file"] == "keep.parquet"
    assert info["rows"] == 80
    assert len(data.load_panel(settings, "keep")) == 80
    assert _files(settings.home) == {"keep.parquet": OTHER[".parquet"], **_beside(settings.home)}


def test_two_imports_of_one_id_at_once_leave_one_whole_file(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(settings, ".parquet")
    check = data.to_panel
    calls: list[int] = []

    def meanwhile(frame: pl.DataFrame, *args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:  # the first import is half way: a second one runs to the end
            worker = threading.Thread(
                target=data.save_upload, args=(settings, "keep", "y.parquet", GOOD[".parquet"])
            )
            worker.start()
            worker.join()
            assert _files(settings.home) == {
                "keep.parquet": GOOD[".parquet"],
                **_beside(settings.home),
                **_temp(settings),
            }
        return check(frame, *args, **kwargs)

    monkeypatch.setattr(data, "to_panel", meanwhile)
    data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    assert len(calls) == 2
    assert _files(settings.home) == {"keep.parquet": OTHER[".parquet"], **_beside(settings.home)}


def _temp(settings: Settings) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in settings.data_dir.iterdir() if p.name.endswith(".tmp")}


# ---- what the old direct write gave: modes and a symlinked dataset ---------------------------


@pytest.fixture
def umask() -> Iterator[None]:
    old = os.umask(0o027)
    try:
        yield
    finally:
        os.umask(old)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_new_dataset_gets_the_umask_mode(settings: Settings, umask: None) -> None:
    data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    assert _mode(settings.data_dir / "keep.parquet") == 0o640


def test_an_existing_dataset_keeps_its_mode(settings: Settings, umask: None) -> None:
    _seed(settings, ".parquet")
    os.chmod(settings.data_dir / "keep.parquet", 0o604)
    data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    assert _mode(settings.data_dir / "keep.parquet") == 0o604


def test_a_symlinked_dataset_stays_a_link_to_the_new_bytes(settings: Settings) -> None:
    store = settings.home / "store"
    store.mkdir()
    real = store / "real.parquet"
    real.write_bytes(GOOD[".parquet"])
    link = settings.data_dir / "keep.parquet"
    link.symlink_to(real)
    with pytest.raises(DataError):
        data.save_upload(settings, "keep", "x.parquet", JUNK)
    assert real.read_bytes() == GOOD[".parquet"] and link.is_symlink()
    assert os.readlink(link) == str(real)
    assert sorted(p.name for p in store.iterdir()) == ["real.parquet"]
    assert _names(settings) == [*BESIDE, "keep.parquet"]
    info = data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    assert link.is_symlink() and os.readlink(link) == str(real)
    assert real.read_bytes() == OTHER[".parquet"]
    assert info["file"] == "keep.parquet" and info["fingerprint"] == _sha(OTHER[".parquet"])
    assert sorted(p.name for p in store.iterdir()) == ["real.parquet"]
    assert _names(settings) == [*BESIDE, "keep.parquet"]


def test_a_dangling_link_gets_the_file_where_it_points(settings: Settings) -> None:
    """As the direct write did: the link's target is created when its directory exists."""
    store = settings.home / "store"
    store.mkdir()
    link = settings.data_dir / "keep.parquet"
    link.symlink_to(store / "gone.parquet")
    info = data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    assert link.is_symlink() and (store / "gone.parquet").read_bytes() == GOOD[".parquet"]
    assert info["fingerprint"] == _sha(GOOD[".parquet"])
    assert sorted(p.name for p in store.iterdir()) == ["gone.parquet"]


def test_a_dangling_link_without_its_directory_is_an_error_naming_the_dataset(
    settings: Settings,
) -> None:
    link = settings.data_dir / "keep.parquet"
    link.symlink_to(settings.home / "nodir" / "gone.parquet")
    with pytest.raises(FileNotFoundError) as caught:
        data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    assert caught.value.filename == str(link)
    assert link.is_symlink() and not (settings.home / "nodir").exists()
    assert _names(settings) == [BESIDE[0], "keep.parquet"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes into a read-only directory")
def test_a_link_into_a_read_only_directory_is_an_error_and_keeps_the_data(
    settings: Settings,
) -> None:
    store = settings.home / "store"
    store.mkdir()
    real = store / "real.parquet"
    real.write_bytes(GOOD[".parquet"])
    link = settings.data_dir / "keep.parquet"
    link.symlink_to(real)
    store.chmod(0o555)
    try:
        with pytest.raises(PermissionError) as caught:
            data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    finally:
        store.chmod(0o755)
    assert caught.value.filename == str(link)
    assert real.read_bytes() == GOOD[".parquet"] and link.is_symlink()
    assert sorted(p.name for p in store.iterdir()) == ["real.parquet"]
    assert _names(settings) == [*BESIDE, "keep.parquet"]


KILLED = """
import os, signal, sys
from pathlib import Path
from vector_trading.services import data
from vector_trading.services.settings import Settings

home = Path(sys.argv[1])
settings = Settings(
    home=home, data_dir=home / "data", alphas_dir=home / "alphas",
    profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
    max_upload_mb=1,
)
data.to_panel = lambda *args, **kwargs: os.kill(os.getpid(), signal.SIGKILL)
data.save_upload(settings, "keep", "x.parquet", Path(sys.argv[2]).read_bytes())
"""


def test_a_killed_import_keeps_the_dataset_and_leaves_only_a_hidden_temporary(
    settings: Settings,
) -> None:
    """SIGKILL during the check: the dataset is kept; the temporary stays, hidden from the
    datasets, until removed (or reused by an import with the same process and thread id)."""
    before = _seed(settings, ".parquet")
    upload = settings.home / "upload.parquet"
    upload.write_bytes(OTHER[".parquet"])
    done = subprocess.run(
        [sys.executable, "-c", KILLED, str(settings.home), str(upload)],
        env=_env(settings.home), capture_output=True, timeout=600,
    )  # fmt: skip
    assert done.returncode == -9, done.stderr
    left = {k: v for k, v in _files(settings.home).items() if k not in before}
    assert list(left) == [n for n in left if n.startswith(".keep.parquet.") and n.endswith(".tmp")]
    assert len(left) == 1
    assert {k: v for k, v in _files(settings.home).items() if k in before} == before
    assert [d["id"] for d in data.list_datasets(settings)] == ["keep"]
    assert data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])["rows"] == 80


# ---- what a direct write refused stays refused, before anything is written -------------------

ROOT = pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file")


def _tree(*folders: Path) -> dict[str, tuple[int, bytes | str]]:
    """Name, mode and bytes (or link text) of every entry of ``folders``."""
    out: dict[str, tuple[int, bytes | str]] = {}
    for folder in folders:
        for p in sorted(folder.iterdir()):
            if p.name.startswith("vt.sqlite"):
                continue
            mode = p.lstat().st_mode
            body: bytes | str = os.readlink(p) if p.is_symlink() else b""
            if stat.S_ISREG(mode):
                body = p.read_bytes()
            out[str(p)] = (mode, body)
    return out


@ROOT
@pytest.mark.parametrize("content", [OTHER[".parquet"], JUNK], ids=["good", "bad"])
def test_a_read_only_dataset_is_refused_and_kept(settings: Settings, content: bytes) -> None:
    _seed(settings, ".parquet")
    target = settings.data_dir / "keep.parquet"
    target.chmod(0o444)
    before = _tree(settings.data_dir)
    with pytest.raises(PermissionError) as caught:
        data.save_upload(settings, "keep", "x.parquet", content)
    assert caught.value.filename == str(target)
    assert _tree(settings.data_dir) == before


@ROOT
def test_a_link_to_a_read_only_file_is_refused_and_kept(settings: Settings) -> None:
    store = settings.home / "store"
    store.mkdir()
    real = store / "real.parquet"
    real.write_bytes(GOOD[".parquet"])
    real.chmod(0o444)
    link = settings.data_dir / "keep.parquet"
    link.symlink_to(real)
    before = _tree(settings.data_dir, store)
    with pytest.raises(PermissionError) as caught:
        data.save_upload(settings, "keep", "x.parquet", OTHER[".parquet"])
    assert caught.value.filename == str(link)
    after = _tree(settings.data_dir, store)
    new = [Path(k) for k in after.keys() - before.keys()]
    assert sorted(p.name for p in new if ".lock" not in p.parts) == BESIDE
    assert {k: after[k] for k in before} == before


def test_a_symlink_loop_is_refused_and_kept(settings: Settings) -> None:
    link = settings.data_dir / "keep.parquet"
    link.symlink_to("keep.parquet")
    with pytest.raises(OSError, match="Too many levels of symbolic links") as caught:
        data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    assert caught.value.errno == errno.ELOOP and caught.value.filename == str(link)
    assert link.is_symlink() and os.readlink(link) == "keep.parquet"
    assert _names(settings) == [BESIDE[0], "keep.parquet"]


def test_a_directory_with_the_dataset_name_is_refused_and_kept(settings: Settings) -> None:
    folder = settings.data_dir / "keep.parquet"
    folder.mkdir()
    (folder / "inside").write_bytes(b"kept")
    with pytest.raises(IsADirectoryError) as caught:
        data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    assert caught.value.filename == str(folder)
    assert (folder / "inside").read_bytes() == b"kept"
    assert _names(settings) == [BESIDE[0], "keep.parquet"]


def test_a_fifo_without_a_reader_is_refused_and_kept(settings: Settings) -> None:
    """The direct write blocked on it for ever; it is now an error that names the file."""
    fifo = settings.data_dir / "keep.parquet"
    os.mkfifo(fifo)
    with pytest.raises(OSError, match="No such device or address") as caught:
        data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    assert caught.value.errno == errno.ENXIO and caught.value.filename == str(fifo)
    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert _names(settings) == [BESIDE[0], "keep.parquet"]


def test_a_fifo_with_a_reader_is_not_a_dataset_file(settings: Settings) -> None:
    fifo = settings.data_dir / "keep.parquet"
    os.mkfifo(fifo)
    reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    try:
        with pytest.raises(DataError, match=r"^'keep\.parquet' is not a regular file\. "):
            data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    finally:
        os.close(reader)
    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert _names(settings) == [BESIDE[0], "keep.parquet"]


def test_a_csv_shadowed_by_a_broken_parquet_is_kept(settings: Settings) -> None:
    """The import's answer is the Parquet's facts; when they fail, the CSV is not replaced."""
    _seed(settings, ".csv")
    (settings.data_dir / "keep.parquet").write_bytes(JUNK)
    before = _files(settings.home)
    with pytest.raises(DataError, match=r"^cannot read keep\.parquet: "):
        data.save_upload(settings, "keep", "x.csv", OTHER[".csv"])
    assert _files(settings.home) == before


def test_a_csv_beside_a_parquet_answers_the_parquet_facts(settings: Settings) -> None:
    _seed(settings, ".csv")
    data.save_upload(settings, "keep", "x.parquet", GOOD[".parquet"])
    info = data.save_upload(settings, "keep", "x.csv", OTHER[".csv"])
    assert info == data.dataset_info(settings, "keep")
    assert info["file"] == "keep.parquet" and info["fingerprint"] == _sha(GOOD[".parquet"])
    assert _files(settings.home) == {
        "keep.csv": OTHER[".csv"],
        "keep.parquet": GOOD[".parquet"],
        **_beside(settings.home),
    }


# ---- BACK-10: the text times of a CSV read as UTC ------------------------------------------

TEXT_CSV = "datetime,symbol,open,high,low,close,volume\n" + "".join(
    f"{when},AAA,1,2,0.5,1.5,{n}\n"
    for n, when in enumerate(
        [
            "2026-03-02",  # a day: its midnight in UTC
            "2026-03-02T01:00:00Z",
            "2026-03-02 02:00:00",  # no offset: UTC
            "2026-03-02T10:00:00+07:00",
            "2026-03-02T04:00:00.5Z",
        ]
    )
)
TEXT_TIMES = [
    datetime(2026, 3, 2, 0, 0, tzinfo=UTC),
    datetime(2026, 3, 2, 1, 0, tzinfo=UTC),
    datetime(2026, 3, 2, 2, 0, tzinfo=UTC),
    datetime(2026, 3, 2, 3, 0, tzinfo=UTC),
    datetime(2026, 3, 2, 4, 0, 0, 500_000, tzinfo=UTC),
]


def test_a_csv_of_one_text_format_reads_as_utc_times(settings: Settings) -> None:
    data.save_upload(settings, "d", "x.csv", GOOD[".csv"])
    frame = data.read_frame(settings, "d")
    assert frame["datetime"].dtype == pl.Datetime("ns", "UTC")
    assert frame["datetime"].to_list() == _panel(30)["datetime"].to_list()


def test_a_csv_that_mixes_text_formats_is_read_cell_by_cell(settings: Settings) -> None:
    info = data.save_upload(settings, "d", "x.csv", TEXT_CSV.encode())
    assert (info["rows"], info["start"], info["end"]) == (
        5, "2026-03-02T00:00:00Z", "2026-03-02T04:00:00Z"
    )  # fmt: skip
    frame = data.read_frame(settings, "d")
    assert frame["datetime"].dtype == pl.Datetime("ns", "UTC")
    assert frame["datetime"].to_list() == TEXT_TIMES
    cut = data.read_frame(settings, "d", start="2026-03-02T01:30:00Z", end="2026-03-02T03:00:00Z")
    assert cut["volume"].to_list() == [2, 3]
    data_cache.clear()
    panel = data.load_panel(settings, "d")  # the Rust read refuses the mix; this read takes it
    assert len(panel) == 5
    assert data.bars(settings, "d", "AAA")["datetime"][-1] == "2026-03-02T04:00:00Z"


def test_a_csv_with_a_cell_that_is_not_a_time_is_still_refused(settings: Settings) -> None:
    bad = TEXT_CSV.replace("2026-03-02T01:00:00Z", "yesterday").encode()
    with pytest.raises(pl.exceptions.PolarsError, match="yesterday"):
        data.save_upload(settings, "d", "x.csv", bad)
    assert not (settings.data_dir / "d.csv").exists()
    (settings.data_dir / "d.csv").write_bytes(bad)  # placed by hand: the text stays text
    frame = data.read_frame(settings, "d")
    assert frame["datetime"].dtype == pl.String
    assert "yesterday" in frame["datetime"].to_list()
    data_cache.clear()
    with pytest.raises(DataError, match="cannot read column 'datetime' as times"):
        data.load_panel(settings, "d")  # the Rust error stands


def test_integer_times_of_a_csv_stay_nanoseconds(settings: Settings) -> None:
    ns = int(START.timestamp()) * 1_000_000_000
    content = f"datetime,symbol,open,high,low,close,volume\n{ns},AAA,1,1,1,1,1\n".encode()
    data.save_upload(settings, "d", "x.csv", content)
    frame = data.read_frame(settings, "d")
    assert frame["datetime"].dtype == pl.Int64
    assert frame["datetime"].to_list() == [ns]
    assert data.dataset_info(settings, "d")["start"] == "2026-01-01T00:01:00Z"


def test_a_preview_of_a_csv_gives_times_not_text(settings: Settings) -> None:
    data.save_upload(settings, "d", "x.csv", TEXT_CSV.encode())
    rows = data.preview(settings, "d", None, 2)["rows"]
    assert [row[0] for row in rows] == TEXT_TIMES[:2]
