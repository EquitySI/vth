"""The command runner: text by default, --json envelope, error codes (Spec 28 section 2)."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from tests.cli.conftest import Out


def test_version_text_json_and_envelope(pbt: Callable[..., Out]) -> None:
    text = pbt("version")
    assert text.code == 0
    assert text.stdout.startswith("vector-trading ")
    assert "{" not in text.stdout
    envelope = pbt("version", "--json").json()
    assert envelope["ok"] is True
    assert envelope["schema"] == "vt.version.v1"
    assert set(envelope["data"]) >= {"version", "engine", "python"}


def test_a_command_that_does_not_stream_rejects_ndjson(pbt: Callable[..., Out]) -> None:
    out = pbt("version", "--ndjson")
    assert out.code == 2  # click usage error


def test_doctor_checks_the_home(pbt: Callable[..., Out]) -> None:
    out = pbt("doctor", "--json")
    assert out.code == 0, out.stdout
    checks = {c["check"]: c["status"] for c in out.json()["data"]["checks"]}
    assert checks["engine"] == "ok"
    assert checks["data"] == "ok"
    assert checks["store"] == "ok"


def test_config_show_lists_the_directories(pbt: Callable[..., Out], home) -> None:
    data = pbt("config", "show", "--json").json()["data"]
    assert data["alphas_dir"] == str(home / "alphas")
    text = pbt("config", "show").stdout
    assert "alphas_dir" in text and str(home) in text


def test_a_cancel_file_stops_a_streaming_command(tmp_path: Path, monkeypatch: Any) -> None:
    """VT_CANCEL_FILE is how the desktop app and the TUI cancel on every system (Windows too)."""
    import shutil
    import threading
    import time

    from typer.testing import CliRunner

    from vector_trading.cli.main import app
    from vector_trading.services import paper

    # This test is about the cancel file: the pre-check of a paper start is left out.
    monkeypatch.setattr(paper.paper_gate, "ready", lambda *args: 2)
    cancel = tmp_path / "cancel"
    monkeypatch.setenv("VT_CANCEL_FILE", str(cancel))
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    runner = CliRunner()
    runner.invoke(app, ["data", "sample", "--bars", "60", "--home", str(home)])
    alphas = Path(__file__).resolve().parents[2] / "alphas"
    shutil.copy(alphas / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    # A followed dataset never ends by itself, so only the cancel file can stop this command.
    threading.Timer(1.5, cancel.touch).start()
    began = time.monotonic()
    out = runner.invoke(
        app,
        [
            "paper",
            "start",
            "-a",
            "sample_momentum",
            "--feed",
            "dataset:sample_panel:follow",
            "--max-order-value",
            "1000",
            "--poll",
            "1",
            "--json",
            "--home",
            str(home),
        ],
    )
    assert time.monotonic() - began < 15
    assert out.exit_code == 4, out.stdout
    assert '"CANCELLED"' in out.stdout
