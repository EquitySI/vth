"""The record of the example fund in a home, and what the home has of it (Spec 18 section 8.8).

``<home>/.examples-fund.json`` keeps the job, its steps and each item with a *mark*: when a
department, agent, schedule or account was created, or the hash of a file. An item that was there
before the setup is not ``owned``, and an undo leaves it. An owned item whose mark differs from the
recorded one was changed or replaced by the person, and an undo leaves it too.

:func:`status` and :func:`listing` only read. No credential is read into an answer.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import VectorTradingError
from vector_trading.services import examples
from vector_trading.services import examples_manifest as manifests
from vector_trading.services.settings import Settings

STATE_FILE: Final = ".examples-fund.json"
STATE_SCHEMA: Final = "vt.examples.fund_state.v1"
#: The step states that end a step.
ENDED: Final = frozenset({"done", "skipped", "needs_secret", "failed"})
#: The phase of a home while a job of each kind runs.
RUNNING: Final[Mapping[str, str]] = {"setup": "running", "undo": "undoing"}
#: The fields of an item that stay in the record.
_PRIVATE: Final = frozenset({"mark", "print"})
_LOST: Final = {"code": "LOST", "message": "the process that ran it stopped"}
#: What an item is in the ``created`` object of a status.
_CREATED: Final[Mapping[str, str]] = {
    "alpha": "alphas",
    "dataset": "datasets",
    "department": "departments",
    "agent": "bots",
    "schedule": "schedules",
    "strategy": "strategies",
    "account": "accounts",
}

Clock = Callable[[], datetime]


def utc() -> datetime:
    return datetime.now(UTC)


def public(item: Mapping[str, Any]) -> dict[str, Any]:
    """An item as a client gets it."""
    return {key: value for key, value in item.items() if key not in _PRIVATE}


# -- the record of a home -------------------------------------------------------------------------


def _fresh(manifest: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": STATE_SCHEMA,
        "phase": "not_set_up",
        "job": None,
        "steps": manifests.waiting_steps(manifest),
        "items": [{**item, "mark": None, "print": None} for item in manifests.items(manifest)],
        "finished_at": None,
    }


def read(home: Path, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The record of this home over the manifest's items; a home without one is not set up."""
    state = _fresh(manifest)
    try:
        kept = json.loads((home / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if not isinstance(kept, dict) or kept.get("schema") != STATE_SCHEMA:
        return state
    known = {(item["kind"], item["id"]): item for item in kept["items"]}
    for item in state["items"]:
        earlier = known.get((item["kind"], item["id"]))
        if earlier is not None and item["state"] != "not_available":
            item.update({key: earlier[key] for key in item if key not in ("name", "step")})
    return {**state, **{key: kept[key] for key in ("phase", "job", "steps", "finished_at")}}


def ended(steps: Sequence[Mapping[str, Any]]) -> int:
    return sum(step["state"] in ENDED for step in steps)


def _created(items: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """The ids of what the home has of the example, by kind; a run by its own id."""
    out: dict[str, list[str]] = {kind: [] for kind in (*_CREATED.values(), "runs", "optimizations")}
    for item in items:
        if item["mark"] is None:
            continue
        if item["kind"] == "run":
            kind = "optimizations" if item["id"].startswith("optimize-") else "runs"
            out[kind].append(str(item["ref"]))
        elif item["kind"] in _CREATED:
            out[_CREATED[item["kind"]]].append(item["id"])
    return out


def document(state: Mapping[str, Any], manifest: Mapping[str, Any], busy: bool) -> dict[str, Any]:
    items = state["items"]
    needs_otp = {row["key"] for row in manifest["accounts"] if row["needs_otp"]}
    open_accounts = [item for item in items if item["state"] in ("needs_secret", "needs_otp")]
    return {
        "manifest": manifests.MANIFEST,
        "phase": state["phase"],
        "job": state["job"],
        "steps": state["steps"],
        "items": [public(item) for item in items],
        "done": ended(state["steps"]),
        "total": manifests.STEP_COUNT,
        "needs": {
            "secrets": sum(item["state"] == "needs_secret" for item in open_accounts),
            "otp": sum(item["id"] in needs_otp for item in open_accounts),
        },
        "created": _created(items),
        "busy": busy,
        "finished_at": state["finished_at"],
    }


def status(home: Path) -> dict[str, Any]:
    """Where the example fund of a home is, and the job that runs or ran last.

    A record that says a job runs while nothing holds the home's lock was left by a process that
    stopped: its running step is ``failed`` with the code ``LOST``.
    """
    manifest = manifests.load()
    state = read(home, manifest)
    locked = examples._running(home)
    if state["phase"] in RUNNING.values() and not locked:
        state = read(home, manifest)  # it may have ended between the two reads
        if state["phase"] in RUNNING.values():
            state["phase"] = "partial"
            for step in state["steps"]:
                if step["state"] == "running":
                    step.update(state="failed", error=dict(_LOST))
    busy = locked and state["phase"] not in RUNNING.values()
    return document(state, manifest, busy)


def listing(settings: Settings, env: Mapping[str, str]) -> dict[str, Any]:
    """``vth examples list``."""
    manifest = manifests.load()
    marks = Marks(settings, None, env, utc)
    there = set()
    for account in manifest["accounts"]:
        with contextlib.suppress(VectorTradingError):
            if marks.account(account["key"]) is not None:
                there.add(account["key"])
    return manifests.listing(manifest, env, there)


# -- what the home has ----------------------------------------------------------------------------


def _hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


class Marks:
    """Reads what identifies an item in this home; ``None`` when the home does not have it."""

    def __init__(self, settings: Settings, store: Any, env: Mapping[str, str], clock: Clock):
        self.settings = settings
        self.store = store
        self.env = env
        self.clock = clock
        self.root = settings.home / "bots"

    def alpha(self, name: str) -> str | None:
        return _hash(self.settings.alphas_dir / f"{name}.py")

    def dataset(self, name: str) -> str | None:
        return _hash(self.settings.data_dir / f"{name}.parquet")

    def file(self, name: str) -> str | None:
        return _hash(self.settings.home / name)

    def run(self, ref: str | None) -> str | None:
        return ref if ref and self.store.find_run(ref) is not None else None

    def departments(self) -> Any:
        from vector_trading.services.bots.departments import Departments

        return Departments(self.root, self.clock)

    def department(self, name: str) -> str | None:
        found = [row for row in self.departments().list() if row.id == name]
        return str(found[0].created_at) if found else None

    def agent(self, name: str) -> str | None:
        from vector_trading.services.bots.model import load_bot

        directory = self.root / name
        return str(load_bot(directory).created_at) if (directory / "bot.json").is_file() else None

    def agent_print(self, name: str) -> str:
        """The hash of everything in an agent's folder."""
        digest = hashlib.sha256()
        for path in sorted(path for path in (self.root / name).rglob("*") if path.is_file()):
            digest.update(f"{path.relative_to(self.root)}\0{_hash(path)}\0".encode())
        return digest.hexdigest()

    def has_schedule(self, agent: str) -> bool:
        from vector_trading.services.bots.schedule_store import ScheduleStore

        return bool(ScheduleStore(self.settings.home, self.clock).list(bot_id=agent))

    def schedule(self, agent: str, name: str) -> str | None:
        from vector_trading.services.bots.errors import BotNotFound, ScheduleNotFound
        from vector_trading.services.bots.schedule_store import ScheduleStore

        try:
            found = ScheduleStore(self.settings.home, self.clock).get(agent, name)
        except (BotNotFound, ScheduleNotFound):
            return None
        return str(found["created_at"])

    def _account(self, key: str) -> Any:
        from vector_trading.connectors.credentials import FileStore

        connector, _, name = key.partition(":")
        return FileStore(self.settings.home / "connectors", env=self.env).load(connector, name)

    def account(self, key: str) -> str | None:
        found = self._account(key)
        return None if found is None else str(found.created_at)

    def signed_in(self, key: str) -> bool:
        found = self._account(key)
        return found is not None and bool(found.has_live_session(self.clock()))


# -- the guide ------------------------------------------------------------------------------------


def guide(manifest: Mapping[str, Any], items: Sequence[Mapping[str, Any]], built: datetime) -> str:
    """The text of ``EXAMPLES.md`` after a setup."""

    def names(kind: str, there: bool = True) -> str:
        found = [i["id"] for i in items if i["kind"] == kind and bool(i["mark"]) is there]
        return ", ".join(f"`{name}`" for name in found) or "none"

    agents = [row for row in manifest["agents"] if not row["available"]]
    missing = "\n".join(f"- `{row['id']}`: {row['reason']}" for row in agents)
    commands = "\n".join(
        str(manifests.account_command(row, any(i["id"] == row["key"] and i["mark"] for i in items)))
        for row in manifest["accounts"]
        if row["kind"] == "sandbox"
    )
    strategy = manifest["strategy"]
    return f"""# The example fund

Set up on {built:%Y-%m-%d %H:%M} UTC by `vth examples setup`. The data is simulated on this PC: it
is **not market data**. Nothing here trades: no agent was started, every schedule is paused, and
every account is a demo account.

## What the home has

- **Alphas**: {names("alpha")}
- **Dataset**: {names("dataset")}, 8 simulated symbols, daily bars 2021 to 2024
- **Runs**: a backtest of each alpha, a comparison, two optimizations and the book's backtest
- **Strategy**: {names("strategy")}, the book of {" and ".join(strategy["alphas"])} in
  `{strategy["file"]}`
- **Departments**: {names("department")}
- **Agents**: {names("agent")}
- **Schedules**, paused: {names("schedule")}
- **Accounts**: {names("account")}; not added: {names("account", False)}

Shown and never hired:

{missing}

## Sandbox accounts

A sandbox account needs its own credentials. Type these at the terminal, which asks for each value;
never paste a key into a chat:

```bash
{commands}
```

## Look around

```bash
vth examples status                      # where the example is
vth bots list
vth runs list
vth backtest --book {strategy["file"]} --validate
```

## Remove it

```bash
vth examples undo     # removes only what the setup made and you did not change
```
"""


__all__ = [
    "ENDED",
    "RUNNING",
    "STATE_FILE",
    "Clock",
    "Marks",
    "document",
    "ended",
    "guide",
    "listing",
    "public",
    "read",
    "status",
    "utc",
]
