"""``data export`` and the import of what it wrote (Spec 27 section 11.7).

A dataset leaves the home only into the folder a person names on their terminal, or as base64 for
a caller that may already read it. The sidecar that comes back with a file is input from outside:
each way it can be wrong is refused, and nothing is imported then.
"""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data, data_export, markets
from vector_trading.services.settings import Settings

VTH = str(Path(sys.executable).parent / "vth")
START = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
posix = pytest.mark.skipif(os.name != "posix", reason="needs a pseudo-terminal and links")

# Runs argv[1:] as the command line of a new terminal, as a person's own call.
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


def _settings(home: Path, max_upload_mb: int = 1) -> Settings:
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True, exist_ok=True)
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=max_upload_mb,
    ).ensure()  # fmt: skip


def _bytes(suffix: str = ".parquet", symbols: tuple[str, ...] = ("AAA", "BBB")) -> bytes:
    frame = pl.DataFrame(
        [
            {
                "datetime": START + timedelta(minutes=i),
                "symbol": symbol,
                "open": 10.0 + i,
                "high": 11.0 + i,
                "low": 9.0 + i,
                "close": 10.5 + i,
                "volume": 100.0,
            }
            for symbol in symbols
            for i in range(20)
        ]
    )
    buffer = io.BytesIO()
    if suffix == ".parquet":
        frame.write_parquet(buffer)
    else:
        frame.write_csv(buffer)
    return buffer.getvalue()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    found = _settings(tmp_path / "home")
    data.save_upload(found, "bars", "bars.parquet", _bytes(), "binance", "spot")
    return found


@pytest.fixture
def out(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def _env(home: Path, **extra: str) -> dict[str, str]:
    environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    return {**environ, "HOME": str(home), **extra}


def _typed(home: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """``vth`` typed by a person on a real pseudo-terminal."""
    return subprocess.run(
        [sys.executable, "-c", TERMINAL, VTH, *args, "--home", str(home)], capture_output=True,
        text=True, env=_env(home, **extra), stdin=subprocess.DEVNULL, timeout=600,
    )  # fmt: skip


def _piped(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [VTH, *args, "--home", str(home)], capture_output=True, text=True, env=_env(home),
        stdin=subprocess.DEVNULL, timeout=600,
    )  # fmt: skip


def _gateway(settings: Settings, *argv: str, stdin: str | None = None) -> dict[str, Any]:
    return runner.run_in_process(
        root_command(), [*argv, "--json"], shared=runner.Shared(settings), stdin=stdin
    )


def _kept_facts(info: dict[str, Any]) -> dict[str, Any]:
    keys = ("fingerprint", "kind", "source", "market", "venues", "rows", "symbols", "interval")
    return {key: info.get(key) for key in keys}


# ---- there and back --------------------------------------------------------------------------


@posix
def test_an_export_imported_elsewhere_keeps_fingerprint_venue_and_rows(
    settings: Settings, out: Path, tmp_path: Path
) -> None:
    done = _typed(settings.home, "data", "export", "bars", "--to", str(out), "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads(done.stdout)
    assert report["schema"] == "vt.data.export.v1"
    assert [f["name"] for f in report["data"]["files"]] == ["bars.parquet", "bars.meta.json"]
    assert (out / "bars.parquet").read_bytes() == (settings.data_dir / "bars.parquet").read_bytes()
    assert (out / "bars.meta.json").read_bytes() == (
        settings.data_dir / "bars.meta.json"
    ).read_bytes()
    assert sorted(p.name for p in out.iterdir()) == ["bars.meta.json", "bars.parquet"]

    other = _settings(tmp_path / "other")
    done = _typed(other.home, "data", "import", str(out / "bars.parquet"), "--id", "bars", "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    there = data.dataset_info(other, "bars")
    here = data.dataset_info(settings, "bars")
    assert _kept_facts(there) == _kept_facts(here)
    assert there["source"] == "binance" and there["market"] == "spot"
    assert data.read_frame(other, "bars").equals(data.read_frame(settings, "bars"))
    assert report["data"]["fingerprint"] == there["fingerprint"]


def test_a_stated_venue_wins_over_the_sidecar(settings: Settings, out: Path) -> None:
    data_export.to_folder(settings, "bars", out)
    carried = data_export.read_beside(out / "bars.parquet")
    assert carried is not None
    info = data.save_upload(
        settings, "again", "bars.parquet", (out / "bars.parquet").read_bytes(), "okx", "spot",
        carried,
    )  # fmt: skip
    assert (info["source"], info["market"]) == ("okx", "spot")


@pytest.mark.parametrize("stored", [".parquet", ".csv"])
def test_csv_comes_out_with_utc_times_and_reads_back(
    settings: Settings, out: Path, stored: str
) -> None:
    data.save_upload(settings, "d", f"d{stored}", _bytes(stored), "binance", "spot")
    report = data_export.to_folder(settings, "d", out, "csv")
    assert [f["name"] for f in report["files"]] == ["d.csv", "d.meta.json"]
    text = (out / "d.csv").read_text()
    if stored == ".csv":  # as it is stored
        assert (out / "d.csv").read_bytes() == (settings.data_dir / "d.csv").read_bytes()
    else:
        assert text.splitlines()[1].startswith("2026-01-01T00:01:00Z,AAA,")
    carried = data_export.read_beside(out / "d.csv")
    other = _settings(out.parent / "other")
    info = data.save_upload(other, "d", "d.csv", (out / "d.csv").read_bytes(), carried=carried)
    assert (info["source"], info["market"], info["rows"]) == ("binance", "spot", 40)


def test_a_sample_stays_a_sample(settings: Settings, out: Path) -> None:
    data.generate_sample(settings, "s", 2, 30, "60m", 7)
    data_export.to_folder(settings, "s", out)
    other = _settings(out.parent / "other")
    carried = data_export.read_beside(out / "s.parquet")
    content = (out / "s.parquet").read_bytes()
    info = data.save_upload(other, "s", "s.parquet", content, carried=carried)
    assert info["kind"] == "sample" and info["venues"] == []


def test_a_csv_dataset_is_not_turned_into_parquet(settings: Settings, out: Path) -> None:
    data.save_upload(settings, "c", "c.csv", _bytes(".csv"))
    with pytest.raises(ConfigError, match="stored as CSV"):
        data_export.to_folder(settings, "c", out, "parquet")
    with pytest.raises(ConfigError, match="--format"):
        data_export.to_folder(settings, "c", out, "json")


# ---- what is written, and where --------------------------------------------------------------


@pytest.mark.parametrize("there", ["bars.parquet", "bars.meta.json"])
def test_an_existing_file_is_refused_without_force(
    settings: Settings, out: Path, there: str
) -> None:
    (out / there).write_bytes(b"mine")
    with pytest.raises(ConfigError, match="--force"):
        data_export.to_folder(settings, "bars", out)
    assert [p.name for p in out.iterdir()] == [there] and (out / there).read_bytes() == b"mine"
    data_export.to_folder(settings, "bars", out, force=True)
    assert (out / there).read_bytes() != b"mine"
    assert len(list(out.iterdir())) == 2


@posix
@pytest.mark.parametrize("there", ["bars.parquet", "bars.meta.json"])
def test_a_link_at_a_target_is_never_written_through(
    settings: Settings, out: Path, there: str
) -> None:
    victim = out.parent / "victim"
    victim.write_bytes(b"mine")
    (out / there).symlink_to(victim)
    (out / "dangling").symlink_to(out.parent / "nowhere")
    with pytest.raises(ConfigError, match="--force"):
        data_export.to_folder(settings, "bars", out)
    data_export.to_folder(settings, "bars", out, force=True)
    assert victim.read_bytes() == b"mine" and not (out / there).is_symlink()
    assert not (out.parent / "nowhere").exists()


@posix
def test_a_link_at_the_temporary_name_is_not_followed(settings: Settings, out: Path) -> None:
    victim = out.parent / "victim"
    victim.write_bytes(b"mine")
    data_export._temporary(out / "bars.parquet").symlink_to(victim)
    data_export.to_folder(settings, "bars", out)
    assert victim.read_bytes() == b"mine"


@pytest.mark.parametrize("dataset", ["../bars", "/etc/passwd", "a/b", "..", ""])
def test_a_dataset_id_is_never_a_path(settings: Settings, out: Path, dataset: str) -> None:
    with pytest.raises((ConfigError, DataError)):
        data_export.to_folder(settings, dataset, out)
    assert list(out.iterdir()) == []


def test_the_folder_must_exist_and_not_be_the_data_folder(settings: Settings, out: Path) -> None:
    with pytest.raises(ConfigError, match="not a folder"):
        data_export.to_folder(settings, "bars", out / "missing")
    with pytest.raises(ConfigError, match="data folder"):
        data_export.to_folder(settings, "bars", settings.data_dir, force=True)
    (out / "bars.parquet").mkdir()
    with pytest.raises(ConfigError, match="is a folder"):
        data_export.to_folder(settings, "bars", out, force=True)


@posix
def test_a_link_in_the_data_folder_sends_no_other_file(settings: Settings, out: Path) -> None:
    secret = out.parent / "secret"
    secret.write_text("token,value\na,b\n")
    (settings.data_dir / "leak.csv").symlink_to(secret)
    for call in (
        lambda: data_export.to_folder(settings, "leak", out),
        lambda: data_export.as_base64(settings, "leak"),
    ):
        with pytest.raises(DataError):
            call()
    assert list(out.iterdir()) == []


@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize("failing", [1, 2])
def test_a_failed_export_leaves_no_part_of_a_file(
    settings: Settings, out: Path, monkeypatch: pytest.MonkeyPatch, failing: int, force: bool
) -> None:
    calls: list[Any] = []

    def failing_put(real: Any) -> Any:
        def put(source: Any, target: Any) -> None:
            if Path(target).parent == out:
                calls.append(target)
                if len(calls) == failing:
                    raise OSError(28, "No space left on device")
            real(source, target)

        return put

    monkeypatch.setattr(os, "replace", failing_put(os.replace))
    monkeypatch.setattr(os, "link", failing_put(os.link))
    with pytest.raises(DataError, match="No space left"):
        data_export.to_folder(settings, "bars", out, force=force)
    assert list(out.iterdir()) == []


# ---- standard output -------------------------------------------------------------------------


def test_the_gateway_gives_the_data_file_as_base64(settings: Settings) -> None:
    done = _gateway(settings, "data", "export", "bars", "--stdout", "--base64")
    assert done["ok"] and done["schema"] == "vt.data.export.v1", done
    stored = (settings.data_dir / "bars.parquet").read_bytes()
    assert base64.b64decode(done["data"]["content"]) == stored
    assert done["data"]["files"] == [{"name": "bars.parquet", "bytes": len(stored)}]
    assert done["data"]["fingerprint"] == data.dataset_info(settings, "bars")["fingerprint"]


@pytest.mark.parametrize("stored", [".parquet", ".csv"])
def test_standard_output_has_the_size_limit(settings: Settings, stored: str) -> None:
    data.save_upload(settings, "big", f"big{stored}", _bytes(stored))
    small = replace(settings, max_upload_mb=0)
    for fmt in (None, "csv"):
        with pytest.raises(DataError, match="VT_MAX_UPLOAD_MB"):
            data_export.as_base64(small, "big", fmt)


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--stdout"],
        ["--base64"],
        ["--to", "x", "--stdout", "--base64"],
        ["--stdout", "--base64", "--force"],
    ],
    ids=" ".join,
)
def test_the_options_must_say_one_way_out(settings: Settings, options: list[str]) -> None:
    done = _gateway(settings, "data", "export", "bars", *options)
    assert done["ok"] is False and done["error"]["code"] == "CONFIG_ERROR", done


# ---- who may name a folder -------------------------------------------------------------------


@pytest.mark.parametrize("spelling", ["--to {}", "--to={}"])
def test_the_gateway_refuses_to(settings: Settings, out: Path, spelling: str) -> None:
    options = spelling.format(out).split(" ")
    for force in ([], ["--force"]):
        done = _gateway(settings, "data", "export", "bars", *options, *force)
        assert done["ok"] is False and done["error"]["code"] == "CONFIG_ERROR", done
        assert "--stdout" in done["error"]["message"]
    assert list(out.iterdir()) == []


@posix
def test_a_pipe_and_a_bot_cannot_name_a_folder(settings: Settings, out: Path) -> None:
    done = _piped(settings.home, "data", "export", "bars", "--to", str(out))
    assert done.returncode != 0 and list(out.iterdir()) == []
    done = _typed(settings.home, "data", "export", "bars", "--to", str(out), VT_BOT_ID="analyst")
    assert done.returncode != 0 and list(out.iterdir()) == []


# ---- the sidecar that comes with a file ------------------------------------------------------


def _beside(settings: Settings, out: Path) -> tuple[Path, dict[str, Any]]:
    """An exported file and its sidecar as a document."""
    data_export.to_folder(settings, "bars", out)
    return out / "bars.parquet", json.loads((out / "bars.meta.json").read_text())


def _changed(document: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    *folders, last = path.split(".")
    target: Any = document
    for key in folders:
        target = target[int(key) if isinstance(target, list) else key]
    target[int(last) if isinstance(target, list) else last] = value
    return document


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("schema", "vt.dataset.v1"),
        ("schema", None),
        ("kind", "venues"),
        ("kind", ["venue"]),
        ("kind", "sample"),
        ("source", "../../etc"),
        ("source", 5),
        ("source", None),
        ("market", "okx/spot"),
        ("market_id", "binance-spot"),
        ("instruments", {}),
        ("instruments.0", "AAA"),
        ("instruments.0.name", None),
        ("instruments.0.name", ""),
        ("instruments.0.name", "A" * 129),
        ("instruments.0.name", "A\x1b[2J"),
        ("instruments.0.vendor_symbol", ["x"]),
        ("instruments.0.unit", "x\ny"),
        ("instruments.0.source", "okx"),
        ("instruments.0.market", None),
        ("instruments.0.scale", 0),
        ("instruments.0.scale", -1),
        ("instruments.0.scale", True),
        ("instruments.0.scale", "1"),
        ("origin", []),
        ("origin.skipped", [1]),
    ],
)
def test_a_wrong_sidecar_is_refused(settings: Settings, out: Path, path: str, value: Any) -> None:
    file, document = _beside(settings, out)
    (out / "bars.meta.json").write_text(json.dumps(_changed(document, path, value)))
    with pytest.raises(DataError, match=r"cannot use bars\.meta\.json"):
        data_export.read_beside(file)


@pytest.mark.parametrize(
    "text",
    [
        b"not json",
        b"\xff\xfe\x00",
        b"[1]",
        b"null",
        b'{"schema": "vt.dataset.v2", "rows": NaN}',
        b"[" * 100_000,
        b'{"a": "' + b"x" * data_export.SIDECAR_LIMIT + b'"}',
    ],
    ids=["text", "bytes", "list", "null", "nan", "deep", "oversized"],
)
def test_a_sidecar_that_is_no_document_is_refused(
    settings: Settings, out: Path, text: bytes
) -> None:
    file, _ = _beside(settings, out)
    (out / "bars.meta.json").write_bytes(text)
    with pytest.raises(DataError, match=r"cannot use bars\.meta\.json"):
        data_export.read_beside(file)


@posix
@pytest.mark.parametrize("kind", ["link", "dangling", "folder", "fifo"])
def test_a_sidecar_that_is_no_regular_file_is_refused(
    settings: Settings, out: Path, kind: str
) -> None:
    file, _ = _beside(settings, out)
    sidecar = out / "bars.meta.json"
    sidecar.rename(out / "real.json")
    if kind == "link":
        sidecar.symlink_to(out / "real.json")
    elif kind == "dangling":
        sidecar.symlink_to(out / "nowhere")
    elif kind == "folder":
        sidecar.mkdir()
    else:
        os.mkfifo(sidecar)
    with pytest.raises(DataError, match=r"cannot use bars\.meta\.json"):
        data_export.read_beside(file)


@pytest.mark.parametrize("names", [("AAA",), ("AAA", "BBB", "CCC")])
def test_a_sidecar_of_other_symbols_imports_nothing(
    settings: Settings, out: Path, names: tuple[str, ...]
) -> None:
    file, document = _beside(settings, out)
    one = document["instruments"][0]
    document["instruments"] = [{**one, "name": name} for name in names]
    (out / "bars.meta.json").write_text(json.dumps(document))
    carried = data_export.read_beside(file)
    other = _settings(out.parent / "other")
    with pytest.raises(DataError, match="describes other data"):
        data.save_upload(other, "bars", "bars.parquet", file.read_bytes(), carried=carried)
    assert not list(other.data_dir.glob("bars*")) and not list(other.data_dir.glob(".bars*"))


def test_a_skipped_symbol_may_be_named_without_bars(settings: Settings, out: Path) -> None:
    file, document = _beside(settings, out)
    document["instruments"].append({**document["instruments"][0], "name": "CCC"})
    document["origin"]["skipped"] = ["CCC"]
    (out / "bars.meta.json").write_text(json.dumps(document))
    carried = data_export.read_beside(file)
    info = data.save_upload(settings, "back", "bars.parquet", file.read_bytes(), carried=carried)
    assert info["symbols"] == ["AAA", "BBB"]


def test_a_market_dataset_keeps_its_market_only_when_the_venues_agree(
    settings: Settings, out: Path
) -> None:
    market = markets.MARKETS[0]
    file, document = _beside(settings, out)
    document.update(
        kind="market", market_id=market.id, source=market.broker, market=market.source_market
    )
    for instrument in document["instruments"]:
        instrument.update(source=market.broker, market=market.source_markets[0])
    (out / "bars.meta.json").write_text(json.dumps(document))
    carried = data_export.read_beside(file)
    assert carried is not None and carried["market_id"] == market.id
    for key, value in (("market_id", "no-such-market"), ("source", "elsewhere")):
        (out / "bars.meta.json").write_text(json.dumps({**document, key: value}))
        with pytest.raises(DataError):
            data_export.read_beside(file)


@posix
def test_a_bad_sidecar_stops_a_typed_import(settings: Settings, out: Path) -> None:
    file, _ = _beside(settings, out)
    (out / "bars.meta.json").write_text("{")
    other = _settings(out.parent / "other")
    done = _typed(other.home, "data", "import", str(file), "--id", "bars", "--json")
    assert done.returncode != 0
    assert json.loads(done.stdout)["error"]["code"] == "DATA_ERROR", done.stdout
    assert not (other.data_dir / "bars.parquet").exists()


def test_only_a_typed_import_reads_a_sidecar(
    settings: Settings, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file, _ = _beside(settings, out)

    def refuse(path: Path) -> None:
        raise AssertionError(f"read the sidecar of {path}")

    monkeypatch.setattr(data_export, "read_beside", refuse)
    done = _gateway(settings, "data", "import", str(file), "--id", "other")
    assert done["error"]["code"] == "CONFIG_ERROR", done
    done = _gateway(
        settings, "data", "import", "-", "--id", "other", "--filename", "bars.parquet",
        "--base64", stdin=base64.b64encode(file.read_bytes()).decode(),
    )  # fmt: skip
    assert done["ok"] and done["data"]["source"] is None, done


def test_a_file_that_appears_during_the_export_is_kept(
    settings: Settings, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = data_export._check_targets
    calls = []

    def check(targets: list[Path], force: bool) -> None:
        real(targets, force)
        calls.append(1)
        if len(calls) == 2:  # after the last look, before the files are put in place
            (out / "bars.parquet").write_bytes(b"mine")

    monkeypatch.setattr(data_export, "_check_targets", check)
    with pytest.raises(ConfigError, match="--force"):
        data_export.to_folder(settings, "bars", out)
    assert [p.name for p in out.iterdir()] == ["bars.parquet"]
    assert (out / "bars.parquet").read_bytes() == b"mine"
