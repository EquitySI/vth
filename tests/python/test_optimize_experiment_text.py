"""``vth optimize --experiment -``: the experiment as text on standard input (issue 477).

The text goes through the loader, keys and value checks of the experiment file
(Spec 12 section 2.4) plus three limits of its own: at most 64 KiB, no YAML anchors or aliases
and no key that names a file. Standard input carries one value, so ``--experiment -`` is refused
together with any other option read from it. The functional tests send the text the way the web
page does: as the ``stdin`` of ``POST /api/v1/cli`` and ``/api/v1/cli/stream``.
"""

from __future__ import annotations

import builtins
import io
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli.commands.experiment import MAX_TEXT_BYTES
from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="probe")
def probe(df, window: int = 10):
    ranks = ta.cs_rank(df["close"].pct_change(window))
    return (ranks >= 0.5) * 1.0
"""

DATASET = "runner_panel"

EXPERIMENT = f"""
alpha: probe
data: {DATASET}
objective: total_return
min_trades: 0
test_frac: 0.4
grid:
  window: [5, 10]
constraint: "window > 1"
top_k_artifacts: 1
backtest:
  slippage_bps: 7
risk:
  max_gross_leverage: 0.5
"""

BASE = f"alpha: probe\ndata: {DATASET}\nmin_trades: 0\ngrid:\n  window: [5, 10]\n"
TEXT = ("optimize", "--experiment", "-")
HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "probe.py").write_text(ALPHA)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=4, bars_per_symbol=400)
    yield tmp_path
    registry.clear()


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _config_json(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    try:
        row = conn.execute("SELECT config_json FROM runs WHERE id=?", (run_id,)).fetchone()
    finally:
        conn.close()
    loaded: dict[str, Any] = json.loads(row[0])
    return loaded


def _runs(settings: Settings) -> int:
    if not settings.db_path.exists():
        return 0
    conn = sqlite3.connect(settings.db_path)
    try:
        count: int = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    finally:
        conn.close()
    return count


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    """``vth <args> --home HOME`` in process, with ``stdin`` as its standard input."""
    runner = CliRunner()

    def run(*args: str, stdin: str | None = None) -> Any:
        return runner.invoke(app, [*args, "--home", str(home)], input=stdin)

    return run


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issue 456).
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
def local(home: Path) -> Callable[..., Any]:
    """``vth <args> --home HOME`` typed by a person on a real terminal."""
    vth_path = str(Path(sys.executable).parent / "vth")

    def run(*args: str) -> Any:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth_path, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return SimpleNamespace(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)

    return run


@pytest.fixture
def touched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every stat of a path under ``outside/``, and every open of one that is not the test
    writing its own file, while the test runs."""
    seen: list[str] = []
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT

    def written(args: tuple[Any, ...], kwargs: dict[str, Any]) -> bool:
        mode = args[0] if args else kwargs.get("mode", kwargs.get("flags", "r"))
        if isinstance(mode, int):
            return bool(mode & writes)
        return any(c in str(mode) for c in "wax+")

    def watch(real: Callable[..., Any], opens: bool) -> Callable[..., Any]:
        def call(path: Any, *args: Any, **kwargs: Any) -> Any:
            ours = isinstance(path, str | os.PathLike) and "outside" in os.fspath(path)
            if ours and not (opens and written(args, kwargs)):
                seen.append(str(os.fspath(path)))
            return real(path, *args, **kwargs)

        return call

    for module, name, opens in ((os, "stat", False), (os, "lstat", False), (os, "open", True),
                                (io, "open", True), (builtins, "open", True)):  # fmt: skip
        monkeypatch.setattr(module, name, watch(getattr(module, name), opens))
    return seen


def _data(out: Any) -> dict[str, Any]:
    assert out.exit_code == 0, out.stdout + out.stderr
    data: dict[str, Any] = json.loads(out.stdout)["data"]
    return data


def _error(out: Any) -> dict[str, Any]:
    assert out.exit_code != 0, out.stdout
    error: dict[str, Any] = json.loads(out.stdout)["error"]
    return error


def _outside(home: Path, name: str, body: str) -> Path:
    path = home / "outside" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(body)
    return path


# ---- the text runs as the file does ----------------------------------------------------------


def test_the_text_and_the_same_file_store_one_config(
    vth: Callable[..., Any], local: Callable[..., Any], home: Path, settings: Settings
) -> None:
    path = home / "sweep.yaml"
    path.write_text(EXPERIMENT)
    by_file = _data(local("optimize", "--config", str(path), "--json"))
    by_text = _data(vth(*TEXT, "--rerun", "--json", stdin=EXPERIMENT))
    assert by_text["run_id"] != by_file["run_id"]
    stored = _config_json(settings, by_text["run_id"])
    assert stored == _config_json(settings, by_file["run_id"])
    assert stored["objective"] == "total_return" and stored["split"]["test_frac"] == 0.4
    assert stored["config"]["slippage_bps"] == 7.0
    assert stored["risk"]["max_gross_leverage"] == 0.5


def test_flags_override_the_text(vth: Callable[..., Any], settings: Settings) -> None:
    flags = ("--objective", "cagr", "-g", "window=[7]", "--max-gross-leverage", "0.8")
    data = _data(vth(*TEXT, *flags, "--test-frac", "0.3", "--json", stdin=EXPERIMENT))
    stored = _config_json(settings, data["run_id"])
    assert stored["objective"] == "cagr" and stored["split"]["test_frac"] == 0.3
    assert [c["window"] for c in stored["combinations"]] == [7]
    assert stored["risk"]["max_gross_leverage"] == 0.8
    assert stored["config"]["slippage_bps"] == 7.0


def test_a_text_of_64_kib_is_read(vth: Callable[..., Any]) -> None:
    text = BASE + "#" * (MAX_TEXT_BYTES - len(BASE.encode()) - 1) + "\n"
    assert len(text.encode()) == MAX_TEXT_BYTES
    assert _data(vth(*TEXT, "--preview", "--json", stdin=text))["combinations"] == 2


# ---- the text is refused ---------------------------------------------------------------------


REFUSED = [
    ("unknown key", BASE + "surprise: 1\n", "unknown keys surprise"),
    ("wrong type", BASE + "jobs: many\n", "'jobs' in the text must be a whole number"),
    (
        "too large",
        BASE + "#" * (MAX_TEXT_BYTES + 1 - len(BASE.encode()) - 1) + "\n",
        "--experiment: the text is larger than 64 KiB",
    ),
    (
        "alias",
        BASE + "risk: &r\n  max_gross_leverage: 0.5\nbacktest: *r\n",
        "--experiment: YAML anchors and aliases are not accepted",
    ),
    (
        "anchor",
        BASE + "constraint: &c 'window > 1'\n",
        "--experiment: YAML anchors and aliases are not accepted",
    ),
    ("not a mapping", "- probe\n", "the experiment text must be a mapping of keys"),
    ("unsafe tag", "alpha: !!python/object/apply:os.system ['true']\n", "not valid YAML"),
]


@pytest.mark.parametrize(("case", "text", "message"), REFUSED, ids=[r[0] for r in REFUSED])
def test_a_bad_text_is_refused(
    case: str, text: str, message: str, vth: Callable[..., Any], settings: Settings
) -> None:
    if case == "too large":
        assert len(text.encode()) == MAX_TEXT_BYTES + 1
    error = _error(vth(*TEXT, "--json", stdin=text))
    assert error["code"] == "CONFIG_ERROR" and message in error["message"], error
    assert _runs(settings) == 0


@pytest.mark.parametrize("key", ["source", "instruments"])
def test_a_key_that_names_a_file_is_refused_without_opening_it(
    key: str, vth: Callable[..., Any], home: Path, settings: Settings, touched: list[str]
) -> None:
    path = _outside(home, "named.txt", "secret")
    touched.clear()
    error = _error(vth(*TEXT, "--json", stdin=BASE + f"{key}: {path}\n"))
    assert error["code"] == "CONFIG_ERROR"
    assert error["message"] == (
        f"--experiment: the key '{key}' names a file; give an experiment file as --config FILE "
        "on your own terminal, or the alpha with 'alpha'"
    )
    assert touched == []
    assert _runs(settings) == 0


def test_a_source_file_flag_is_not_opened(
    vth: Callable[..., Any], home: Path, settings: Settings, touched: list[str]
) -> None:
    path = _outside(home, "src.py", ALPHA)
    touched.clear()
    error = _error(vth(*TEXT, "--source", str(path), "--json", stdin=BASE))
    assert error["code"] == "CONFIG_ERROR"
    assert touched == []
    assert _runs(settings) == 0


@pytest.mark.parametrize("flag", ["--config", "--source", "--risk", "--sectors"])
def test_a_second_stdin_option_is_refused(
    flag: str, vth: Callable[..., Any], settings: Settings
) -> None:
    error = _error(vth(*TEXT, flag, "-", "--json", stdin=EXPERIMENT))
    assert error["code"] == "CONFIG_ERROR"
    assert error["message"] == (
        f"--experiment - and {flag} - both read standard input, which carries one value; give "
        "one of them on standard input."
    )
    assert _runs(settings) == 0


def test_an_experiment_file_in_config_is_refused_with_the_text(
    vth: Callable[..., Any], home: Path, settings: Settings, touched: list[str]
) -> None:
    path = _outside(home, "sweep.yaml", EXPERIMENT)
    touched.clear()
    error = _error(vth(*TEXT, "--config", str(path), "--json", stdin=EXPERIMENT))
    assert error["code"] == "CONFIG_ERROR"
    assert "an experiment file in --config cannot be given together" in error["message"]
    assert touched == []
    assert _runs(settings) == 0


def test_a_file_name_for_experiment_is_refused(
    vth: Callable[..., Any], home: Path, touched: list[str]
) -> None:
    path = _outside(home, "x.yaml", EXPERIMENT)
    touched.clear()
    error = _error(vth("optimize", "--experiment", str(path), "--json", stdin=EXPERIMENT))
    assert error["code"] == "CONFIG_ERROR"
    assert error["message"] == (
        f"--experiment takes only - (the text on standard input), got {str(path)!r}; give an "
        "experiment file as --config FILE"
    )
    assert touched == []


# ---- functional: the server gateway, as the web page sends it ---------------------------------


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    with TestClient(create_app(settings, scheduler=False)) as opened:
        yield opened


def test_the_gateway_previews_the_text(client: Any) -> None:
    body = {"argv": [*TEXT, "--preview"], "stdin": EXPERIMENT}
    answer = client.post("/api/v1/cli", json=body, headers=HEADERS).json()
    assert answer["ok"] is True, answer
    assert answer["data"]["combinations"] == 2


def test_a_job_of_the_text_stores_a_run(client: Any, settings: Settings) -> None:
    body = {"argv": list(TEXT), "stdin": EXPERIMENT}
    job = client.post("/api/v1/cli/stream", json=body, headers=HEADERS)
    last = json.loads(job.text.strip().splitlines()[-1])
    assert last["event"] == "result" and last["ok"] is True, last
    stored = _config_json(settings, last["data"]["run_id"])
    assert stored["objective"] == "total_return"
    assert stored["config"]["slippage_bps"] == 7.0


def test_the_gateway_still_refuses_an_experiment_file(
    client: Any, home: Path, settings: Settings, touched: list[str]
) -> None:
    path = _outside(home, "sweep.yaml", EXPERIMENT)
    touched.clear()
    body = {"argv": ["optimize", "--config", str(path), "--preview"]}
    answer = client.post("/api/v1/cli", json=body, headers=HEADERS).json()
    assert answer["ok"] is False and answer["error"]["code"] == "CONFIG_ERROR"
    assert "read only on a command a person types" in answer["error"]["message"]
    assert touched == []
    assert _runs(settings) == 0


def test_the_phone_cannot_send_the_text(settings: Settings) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.server.remote import RemoteConfig

    remote = create_app(settings, remote=RemoteConfig(name="ws", host="127.0.0.1", port=8765))
    with TestClient(remote) as phone:
        code = remote.state.remote.store.create_code(ttl_seconds=300)
        paired = phone.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "phone", "platform": "ios"},
        ).json()
        headers = {"Authorization": f"Bearer {paired['token']}"}
        for route in ("/api/v1/cli", "/api/v1/cli/stream"):
            answer = phone.post(
                route, json={"argv": [*TEXT, "--preview"], "stdin": EXPERIMENT}, headers=headers
            )
            assert answer.status_code == 403
            error = answer.json()["error"]
            assert error["kind"] == "FORBIDDEN_COMMAND"
            assert error["details"]["reason"] == "command"
    assert _runs(settings) == 0


def test_a_person_may_still_run_an_experiment_file(
    local: Callable[..., Any], home: Path, settings: Settings
) -> None:
    path = home / "sweep.yaml"
    path.write_text(EXPERIMENT)
    data = _data(local("optimize", "--config", str(path), "--json"))
    assert _config_json(settings, data["run_id"])["objective"] == "total_return"
