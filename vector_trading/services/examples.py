"""Generate examples (Spec 18 section 8): fifteen steps, one ``vth`` command at a time.

The steps copy the demo alphas the wheel ships, make a simulated dataset, backtest, compare and
optimize the demos, create a department with three bots, backtest a two-leg book and write
``EXAMPLES.md``. Each command
runs as a child process with ``VT_EXAMPLES_RUN=1``, so its run raises no alert; the job records one
``examples_done`` alert at its end. Everything is generated on the PC: no step uses the network, a
harness or an API key, and no bot is started.

Files of a home: ``.examples.lock`` (one generate at a time), ``.examples-seeded`` (the marker,
which holds the last result), ``examples.log`` and ``EXAMPLES.md``.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

from vector_trading.errors import CancelledError, ConfigError, VectorTradingError
from vector_trading.examples import book as example_book
from vector_trading.services import alerts as alerts_service
from vector_trading.services.bots._lock import _try_lock, _unlock
from vector_trading.services.settings import Settings

DATASET = "example_sim"
SYMBOLS = "ALPHA,BRAVO,CHARLIE,DELTA,ECHO,FOXTROT,GOLF,HOTEL"
PROFILE = "binance_perp"
DEMOS = ("demo_momentum", "demo_reversion", "demo_trend", "demo_blend")
DEPARTMENT = "research"
#: Id, name and template of the bots the examples create.
BOTS = (
    ("demo-researcher", "Demo researcher", "quant-researcher"),
    ("demo-backtester", "Demo backtester", "backtester"),
    ("demo-risk", "Demo risk officer", "risk-officer"),
)

#: The step that backtests the example book (Spec 18 section 8.2): it first copies the example
#: profiles and makes the futures dataset the book reads.
BOOK_STEP = 14

LOCK = ".examples.lock"
MARKER = ".examples-seeded"
LOG = "examples.log"
GUIDE = "EXAMPLES.md"
BOOK_FILE = "example_book.yaml"

STEP_SCHEMA = "vt.examples.step.v1"
CREATED_KINDS = ("alphas", "datasets", "runs", "optimizations", "departments", "bots")

#: Error codes that say a step's work is already there.
_EXISTS = frozenset({"DEPARTMENT_EXISTS", "BOT_EXISTS"})
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_POLL_SECONDS = 0.2
_STOP_SECONDS = 10.0
_ERROR_LIMIT = 500
_ALERT_ERROR_LIMIT = 120


class ExamplesBusy(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """Another ``examples generate`` holds the lock of this home."""


@dataclass(frozen=True)
class Step:
    """One step of Spec 18 section 8.2."""

    index: int
    label: str
    #: The ``vth`` arguments, or ``None`` for a step this process does itself.
    args: tuple[str, ...] | None
    #: The kind of ``created`` the step adds to, if any.
    kind: str | None = None
    #: The id it creates when that is known before it runs; else its run id is read.
    item: str | None = None
    #: The steps whose output this one reads.
    needs: tuple[int, ...] = ()


@dataclass(frozen=True)
class Outcome:
    """How one child command ended."""

    exit_code: int
    stdout: str
    stderr: str


#: Runs ``vth <args>`` and says how it ended.
Spawn = Callable[[Sequence[str]], Outcome]


def steps() -> tuple[Step, ...]:
    """The fifteen steps, in order."""
    run = ("-d", DATASET, "-p", PROFILE)
    data = (1, 2)  # the demo alphas and the dataset
    out = [
        Step(1, "copy the demo alphas", None, "alphas"),
        Step(
            2,
            f"download the simulated dataset {DATASET}",
            ("data", "download", "--id", DATASET, "-s", "synthetic", "-m", "factor-sim",
             "--symbols", SYMBOLS, "--interval", "1d", "--start", "2021-01-01",
             "--end", "2024-12-31"),
            "datasets",
            DATASET,
        ),
    ]  # fmt: skip
    for name in DEMOS:
        backtest = ("backtest", "-a", name, *run)
        out.append(Step(len(out) + 1, f"backtest {name}", backtest, "runs", needs=data))
    out += [
        Step(
            7,
            "compare demo_trend raw and risk-managed",
            ("compare", "-a", "demo_trend", *run),
            "runs",
            needs=data,
        ),
        Step(
            8,
            "optimize demo_momentum, train and test",
            ("optimize", "-a", "demo_momentum", *run, "-g", "lookback=[10,20,40,60]"),
            "optimizations",
            needs=data,
        ),
        Step(
            9,
            "optimize demo_reversion, walk-forward",
            ("optimize", "-a", "demo_reversion", *run, "-g", "window=[2,3,5,10]",
             "--walk-forward", "rolling", "--window-bars", "500", "--step-bars", "250"),
            "optimizations",
            needs=data,
        ),
        Step(
            10,
            f"create the department {DEPARTMENT}",
            ("departments", "create", DEPARTMENT, "--name", "Research",
             "--description", "Alphas, backtests and optimizations"),
            "departments",
            DEPARTMENT,
        ),
    ]  # fmt: skip
    for bot_id, name, template in BOTS:
        args = ("bots", "create", bot_id, "--name", name, "--department", DEPARTMENT,
                "--template", template)  # fmt: skip
        label = f"create the bot {bot_id}"
        out.append(Step(len(out) + 1, label, args, "bots", bot_id, needs=(10,)))
    book = json.dumps(example_book.book_mapping(), separators=(",", ":"))
    out.append(
        Step(
            BOOK_STEP,
            f"backtest the example book {example_book.BOOK_NAME}",
            ("backtest", "--book-json", book),
            "runs",
            needs=data,
        )
    )
    out.append(Step(len(out) + 1, f"write the guide {GUIDE}", None))
    return tuple(out)


def child_argv(args: Sequence[str]) -> list[str]:
    """The command line of one step: this interpreter, or the frozen executable itself.

    ``-P`` keeps the working directory off the import path, as the ``vth`` program does.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    code = "from vector_trading.cli.main import main; main()"
    return [sys.executable, "-P", "-c", code, *args]


def child_env(settings: Settings) -> dict[str, str]:
    """This process's environment, pointed at the same folders, with the run alerts off."""
    return {
        **os.environ,
        "VT_HOME": str(settings.home),
        "VT_DATA_DIR": str(settings.data_dir),
        "VT_ALPHAS_DIR": str(settings.alphas_dir),
        "VT_PROFILES_DIR": str(settings.profiles_dir),
        "VT_DB_PATH": str(settings.db_path),
        "VT_EXAMPLES_RUN": "1",
    }


def _spawner(settings: Settings, cancel: Any) -> Spawn:
    """Runs a step as a child process and stops it when this job is cancelled."""
    env = child_env(settings)

    def spawn(args: Sequence[str]) -> Outcome:
        child = subprocess.Popen(  # noqa: S603 - the vth program and fixed arguments
            child_argv(args),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            while True:
                try:
                    out, err = child.communicate(timeout=_POLL_SECONDS)
                    return Outcome(child.returncode, out, err)
                except subprocess.TimeoutExpired:
                    _stop_if_cancelled(cancel)
        finally:
            _end(child)

    return spawn


def _end(child: subprocess.Popen[str]) -> None:
    """Ends a child that is still running (the job was cancelled or failed)."""
    if child.poll() is not None:
        return
    child.terminate()
    try:
        child.communicate(timeout=_STOP_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()


def _stop_if_cancelled(cancel: Any) -> None:
    if cancel is not None and cancel.cancelled:
        raise CancelledError("cancelled")


# -- the home -------------------------------------------------------------------------------------


def _not_writable(home: Path) -> ConfigError:
    return ConfigError(
        f"Cannot create the examples: the home folder {home} is not writable. "
        "Give your user write access to it, then try again."
    )


@contextlib.contextmanager
def home_lock(home: Path) -> Iterator[None]:
    """One generate per home. The home's own permissions are left as they are."""
    try:
        home.mkdir(parents=True, exist_ok=True)
        if not os.access(home, os.W_OK):
            raise _not_writable(home)
        fd = os.open(home / LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise _not_writable(home) from exc
    try:
        try:
            _try_lock(fd)
        except OSError as exc:
            raise ExamplesBusy("Examples are being generated already.") from exc
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                _unlock(fd)
    finally:
        os.close(fd)


def _running(home: Path) -> bool:
    """Whether a generate holds the home's lock; nothing is created."""
    try:
        fd = os.open(home / LOCK, os.O_RDWR)
    except OSError:
        return False
    try:
        _try_lock(fd)
    except OSError:
        return True
    else:
        with contextlib.suppress(OSError):
            _unlock(fd)
        return False
    finally:
        os.close(fd)


def _empty_created() -> dict[str, list[str]]:
    return {kind: [] for kind in CREATED_KINDS}


def _read_record(home: Path) -> dict[str, Any] | None:
    """The last result the marker holds, or ``None`` when no generate has ended here.

    A marker the container's earlier script wrote holds only the time it ran.
    """
    try:
        text = (home / MARKER).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    with contextlib.suppress(ValueError):
        record = json.loads(text)
        if isinstance(record, dict) and isinstance(record.get("result"), dict):
            return record
    at = None
    with contextlib.suppress(ValueError):
        at = datetime.fromisoformat(text.strip()).astimezone(UTC).strftime(_TIME_FORMAT)
    result: dict[str, Any] = {
        "already": False,
        "started": at,
        "finished": at,
        "done": 0,
        "failed": 0,
        "skipped": 0,
        "steps": [],
        "created": _empty_created(),
        "guide": GUIDE,
    }
    return {"result": result, "compare_run": None}


def _write(path: Path, text: str) -> None:
    """Replaces a file of the home in one move."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def status(home: Path) -> dict[str, Any]:
    """``vt.examples.status.v1``."""
    record = _read_record(home)
    result: Mapping[str, Any] = record["result"] if record else {}
    return {
        "generated": record is not None,
        "at": result.get("finished"),
        "done": result.get("done", 0),
        "failed": result.get("failed", 0),
        "running": _running(home),
        "guide": result.get("guide"),
    }


# -- the steps ------------------------------------------------------------------------------------


def copy_demo_alphas(alphas_dir: Path) -> list[str]:
    """Writes the demo alphas the folder does not hold; a file that exists stays as it is."""
    alphas_dir.mkdir(parents=True, exist_ok=True)
    shipped = resources.files("vector_trading.examples.alphas")
    for name in DEMOS:
        content = shipped.joinpath(f"{name}.py").read_bytes()
        with contextlib.suppress(FileExistsError), (alphas_dir / f"{name}.py").open("xb") as file:
            file.write(content)
    return list(DEMOS)


def _futures_dataset(settings: Settings) -> None:
    """Makes the dataset ``example_fut``: the simulated index future, with the ``contract`` each
    bar belongs to. The ``synthetic`` source makes the bars on this PC; a download keeps no
    ``contract`` column yet, so the file is written here and imported as an uploaded file is."""
    import io

    import polars as pl

    from vector_trading.services import data as data_service
    from vector_trading.services.sources.base import DownloadRequest, parse_day
    from vector_trading.services.sources.synthetic import SyntheticSource

    now = datetime.now(UTC)
    request = DownloadRequest(
        "synthetic",
        "futures-sim",
        [example_book.FUTURES_SYMBOL],
        "1d",
        parse_day(example_book.DATA_START, now),
        parse_day(example_book.DATA_END, now),
    )
    source = SyntheticSource()
    bars = [bar for chunk in source.plan(request) for bar in source.fetch(chunk, request)]
    frame = pl.DataFrame(
        {
            "datetime": [bar.end for bar in bars],
            "symbol": [example_book.FUTURES_SYMBOL] * len(bars),
            "open": [bar.open for bar in bars],
            "high": [bar.high for bar in bars],
            "low": [bar.low for bar in bars],
            "close": [bar.close for bar in bars],
            "volume": [bar.volume for bar in bars],
            "contract": [getattr(bar, "contract", "") for bar in bars],
        },
        schema={
            "datetime": pl.Datetime("ns", "UTC"),
            "symbol": pl.String,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "contract": pl.String,
        },
    )
    buffer = io.BytesIO()
    frame.write_parquet(buffer)
    name = example_book.FUTURES_DATASET
    data_service.save_upload(
        settings, name, f"{name}.parquet", buffer.getvalue(), "synthetic", "futures-sim"
    )


def prepare_book(settings: Settings) -> None:
    """What the example book reads besides ``example_sim``: its two profiles in the home's
    profiles folder and the dataset ``example_fut``, and the book itself as ``example_book.yaml``
    in the home, for ``vth backtest --book``. A file that exists stays as it is."""
    settings.profiles_dir.mkdir(parents=True, exist_ok=True)
    for market_id, text in example_book.PROFILES.items():
        with (
            contextlib.suppress(FileExistsError),
            (settings.profiles_dir / f"{market_id}.yaml").open("x", encoding="utf-8") as file,
        ):
            file.write(text)
    name = example_book.FUTURES_DATASET
    if not (settings.data_dir / f"{name}.parquet").is_file():
        _futures_dataset(settings)
    with (
        contextlib.suppress(FileExistsError),
        (settings.home / BOOK_FILE).open("x", encoding="utf-8") as file,
    ):
        file.write(example_book.BOOK_YAML)


def _answer(stdout: str) -> dict[str, Any]:
    """The envelope a child printed, or an empty mapping."""
    try:
        envelope = json.loads(stdout)
    except ValueError:
        return {}
    return envelope if isinstance(envelope, dict) else {}


def _error_of(outcome: Outcome) -> dict[str, str]:
    """``code`` and ``message`` of a command that failed."""
    error = _answer(outcome.stdout).get("error")
    if isinstance(error, dict) and error.get("code"):
        code, message = str(error["code"]), str(error.get("message", ""))
    else:
        tail = (outcome.stderr.strip() or outcome.stdout.strip()).splitlines()[-3:]
        code, message = "INTERNAL", " | ".join(tail) or f"exit {outcome.exit_code}"
    return {"code": code, "message": message[:_ERROR_LIMIT]}


@dataclass
class _Done:
    """What one step ended with."""

    state: str  # ok | failed | skipped
    error: dict[str, str] | None
    items: list[str]
    #: Whether a backtest answered with a stored run of the same inputs.
    reused: bool = False


def _run_command(step: Step, args: tuple[str, ...], spawn: Spawn) -> _Done:
    outcome = spawn((*args, "--json", "--quiet"))
    if outcome.exit_code != 0:
        error = _error_of(outcome)
        if error["code"] not in _EXISTS:
            return _Done("failed", error, [])
        return _Done("ok", None, [step.item] if step.item else [])
    data = _answer(outcome.stdout).get("data")
    data = data if isinstance(data, dict) else {}
    item = step.item or data.get("run_id")
    return _Done("ok", None, [str(item)] if item else [], bool(data.get("reused")))


def _stored(store: Any, run_id: str | None) -> bool:
    return bool(run_id) and store.find_run(run_id) is not None


def _guide(built: datetime, states: Mapping[int, str]) -> str:
    def mark(*indexes: int) -> str:
        bad = any(states.get(index) != "ok" for index in indexes)
        return " (not all made: see examples.log)" if bad else ""

    bots = ", ".join(f"`{bot_id}`" for bot_id, _name, _template in BOTS)
    alphas = ", ".join(f"`{name}`" for name in DEMOS)
    return f"""# The examples

Built on {built:%Y-%m-%d %H:%M} UTC by `vth examples generate`. Everything here is simulated and
generated on this PC: it is **not market data**. Delete it any time.

## What was created

- **Dataset `{DATASET}`**{mark(2)}: 8 symbols, daily bars 2021-01-01 to 2024-12-31, from the
  `factor-sim` market of the `synthetic` source. One shared market factor; every symbol has a slow
  trend and a fast gap that reverts (Spec 27).
- **Alphas** in `alphas/`{mark(1)}: {alphas}. Open them in Alphas to read the code and the
  parameters.
- **Runs**{mark(3, 4, 5, 6)}: one backtest per demo alpha on profile `{PROFILE}`. A comparison of
  `demo_trend` with its risk controls{mark(7)}. An optimization of `demo_momentum` over
  `lookback` with a train and test split{mark(8)}: a short lookback fails and a long one earns. A
  walk-forward optimization of `demo_reversion` over `window`{mark(9)}. They are on the Runs page.
- **A book**{mark(14)}: `{example_book.BOOK_NAME}`, two legs on simulated data: long stocks (the
  `demo_momentum` alpha on `{DATASET}`, profile `{example_book.STOCK_PROFILE}`, kind stock) hedged
  by a short index future (dataset `{example_book.FUTURES_DATASET}`, profile
  `{example_book.FUTURE_PROFILE}`, kind future, rolled each month). Both profiles are in
  `profiles/` and the book is `{BOOK_FILE}` in this folder; its run is on the Runs page, with each
  leg beside the book.
- **Bots** in the `{DEPARTMENT}` department{mark(10, 11, 12, 13)}: {bots}, made from the shipped
  templates. None was started. They have no harness: choose one in a bot's settings to chat with
  it.

## Read it

Open Alphas, Runs, Bots and Data. Or on the command line:

```bash
vth runs list
vth alphas show demo_momentum
vth bots list
vth backtest --book {BOOK_FILE} --validate     # check the book; nothing is computed
```

## Run it again

```bash
vth examples generate --force     # the same inputs reuse the stored runs
```

A failed step is written to `examples.log` in this folder.
"""


def _log_line(step: Step, done: _Done, seconds: float) -> str:
    if done.state == "ok":
        return f"ok       {step.label} ({seconds:.1f}s)"
    if done.error is None:
        return f"skipped  {step.label}: a step it needs did not succeed"
    message = " ".join(done.error["message"].split())
    return f"FAILED   {step.label}: {done.error['code']}: {message}"


def _record_alert(
    settings: Settings, clock: Callable[[], datetime], result: Mapping[str, Any]
) -> None:
    """The one ``examples_done`` alert of a run (Spec 30 sections 14.2 to 14.5)."""
    done, failed, skipped = result["done"], result["failed"], result["skipped"]
    message = f"{done} of {len(result['steps'])} steps done."
    subject = "Examples ready"
    if failed:
        named = "; ".join(
            f"{row['label']} "
            f"({alerts_service.clean(row['error']['message'], _ALERT_ERROR_LIMIT).rstrip('.')})"
            for row in result["steps"]
            if row["state"] == "failed"
        )
        message = (
            f"{done} of {len(result['steps'])} steps done; failed: {named}. "
            "Run the failed steps again from Overview on the PC."
        )
        subject = f"Examples ready, {failed} {'step' if failed == 1 else 'steps'} failed"
    alerts_service.AlertStore(settings.db_path, clock).record(
        "examples_done",
        "warning" if failed else "info",
        "examples",
        "examples",
        "/",
        subject,
        message,
        {"done": done, "failed": failed, "skipped": skipped},
    )


def generate(
    settings: Settings,
    store: Any,
    *,
    force: bool = False,
    cancel: Any = None,
    on_step: Callable[[dict[str, Any]], None] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    spawn: Spawn | None = None,
) -> dict[str, Any]:
    """``vt.examples.generate.v1``: run every step, or answer the last result.

    A step whose input failed is skipped; any other failure never stops the rest. Raises
    ``ExamplesBusy``, ``ConfigError`` when the home is not writable, and ``CancelledError``; a
    cancelled run writes no marker and raises no alert.
    """
    home = settings.home
    with home_lock(home):
        record = _read_record(home)
        if record is not None and not force:
            return {**record["result"], "already": True}
        run_step = spawn or _spawner(settings, cancel)
        previous_compare = record.get("compare_run") if record else None
        compare_run: str | None = None
        trend_reused = False
        started = clock().astimezone(UTC)
        log = [f"examples {started:%Y-%m-%d %H:%M:%S} UTC"]
        rows: list[dict[str, Any]] = []
        states: dict[int, str] = {}
        created = _empty_created()
        plan = steps()

        def tell(step: Step, state: str, error: Any, items: list[str]) -> None:
            if on_step is not None:
                on_step(
                    {
                        "schema": STEP_SCHEMA,
                        "index": step.index,
                        "total": len(plan),
                        "label": step.label,
                        "state": state,
                        "error": error,
                        "created": {step.kind: items} if step.kind and items else {},
                    }
                )

        for step in plan:
            _stop_if_cancelled(cancel)
            begun = time.monotonic()
            if any(states[needed] != "ok" for needed in step.needs):
                done = _Done("skipped", None, [])
            else:
                tell(step, "running", None, [])
                try:
                    if step.index == 1:
                        done = _Done("ok", None, copy_demo_alphas(settings.alphas_dir))
                    elif step.args is None:
                        _write(home / GUIDE, _guide(started, states))
                        done = _Done("ok", None, [])
                    elif step.index == BOOK_STEP:
                        prepare_book(settings)
                        done = _run_command(step, step.args, run_step)
                    elif (
                        step.args[0] == "compare"
                        and trend_reused
                        and _stored(store, previous_compare)
                    ):
                        # `compare` stores a new run each time: keep the one with these inputs.
                        done = _Done("ok", None, [str(previous_compare)])
                    else:
                        done = _run_command(step, step.args, run_step)
                except (OSError, VectorTradingError) as exc:
                    code = "CONFIG_ERROR" if isinstance(exc, OSError) else exc.code
                    error = {"code": code, "message": str(exc)[:_ERROR_LIMIT]}
                    done = _Done("failed", error, [])
            _stop_if_cancelled(cancel)  # a cancelled child is not a failed step
            states[step.index] = done.state
            if step.label == "backtest demo_trend":
                trend_reused = done.reused
            if step.args is not None and step.args[0] == "compare" and done.items:
                compare_run = done.items[0]
            if step.kind:
                created[step.kind] += done.items
            rows.append(
                {
                    "index": step.index,
                    "label": step.label,
                    "state": done.state,
                    "error": done.error,
                }
            )
            log.append(_log_line(step, done, time.monotonic() - begun))
            tell(step, done.state, done.error, done.items)

        result = {
            "already": False,
            "started": started.strftime(_TIME_FORMAT),
            "finished": clock().astimezone(UTC).strftime(_TIME_FORMAT),
            "done": sum(state == "ok" for state in states.values()),
            "failed": sum(state == "failed" for state in states.values()),
            "skipped": sum(state == "skipped" for state in states.values()),
            "steps": rows,
            "created": created,
            "guide": GUIDE,
        }
        with (home / LOG).open("a", encoding="utf-8") as file:
            file.write("\n".join(log) + "\n")
        _write(home / MARKER, json.dumps({"result": result, "compare_run": compare_run}) + "\n")
        _record_alert(settings, clock, result)
    return result


__all__ = [
    "ExamplesBusy",
    "Outcome",
    "Step",
    "child_argv",
    "child_env",
    "copy_demo_alphas",
    "generate",
    "home_lock",
    "status",
    "steps",
]
