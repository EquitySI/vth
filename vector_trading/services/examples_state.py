"""The record of the example fund in a home, and what the home has of it (Spec 18 section 8.8).

``<home>/.examples-fund.json`` keeps the job, its steps and each item with a *mark*: when a
department or account was created, the same and a hash of the settings for an agent or schedule, or
the hash of a file. An item that was there before the setup is not ``owned``, and an undo leaves
it. An owned item whose mark differs from the recorded one was changed or replaced by the person,
and an undo leaves it too.

:func:`status` and :func:`listing` only read. No credential is read into an answer.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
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
_PRIVATE: Final = frozenset({"mark", "print", "changed"})
#: How a harness names the file that it reads in place of ``AGENTS.md``.
_HARNESS_FILE: Final = re.compile(r"[A-Z]+\.md")
#: What an item is before a setup made it and after an undo removed it.
GONE: Final[Mapping[str, Any]] = {
    "state": "waiting",
    "reason": None,
    "owned": False,
    "ref": None,
    "mark": None,
    "print": None,
    "changed": False,
}
#: The fields of an agent or a schedule that are no setting: a run or an edit stamps them.
_STAMPS: Final = frozenset({"created_at", "updated_at", "state"})
#: The settings of a schedule, as ``vth bots schedules show`` names them.
_SCHEDULE_FIELDS: Final = (
    "name",
    "kind",
    "prompt",
    "trigger",
    "enabled",
    "harness",
    "model",
    "reasoning",
    "misfire",
    "catchup_minutes",
    "timeout_minutes",
)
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
        "items": [
            {**item, "mark": None, "print": None, "changed": False}
            for item in manifests.items(manifest)
        ],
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
            kept_keys = (item.keys() & earlier.keys()) - {"name", "step"}
            item.update({key: earlier[key] for key in kept_keys})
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


def _mark(created_at: object, settings: Mapping[str, Any]) -> str:
    """When an agent or schedule was created and the hash of its settings."""
    text = json.dumps(settings, sort_keys=True, default=str)
    return f"{created_at} {hashlib.sha256(text.encode()).hexdigest()}"


def _settings(record: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key not in _STAMPS}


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
        """The mark of an agent. Its settings are what a person sets and no turn writes:
        ``bot.json``, the department, the instructions and the skills."""
        from vector_trading.services.bots.model import load_bot
        from vector_trading.services.bots.paths import SKILLS_PARTS, SOUL_FILE
        from vector_trading.services.bots.skill_switch import disabled

        directory = self.root / name
        if not (directory / "bot.json").is_file():
            return None
        bot = asdict(load_bot(directory))
        settings = {
            **_settings(bot),
            "department": self.departments().department_of(name)[0],
            "instructions": self._instructions(directory),
            "soul": _hash(directory / SOUL_FILE),
            "skills": self._print(directory.joinpath(*SKILLS_PARTS)),
            "skills_off": sorted(disabled(self.root, name)),
        }
        return _mark(bot["created_at"], settings)

    @staticmethod
    def _instructions(directory: Path) -> dict[str, str | None]:
        """The instructions of an agent that a person wrote, by file: the text above the marker of
        ``AGENTS.md``, and a file for one harness that is not generated (Spec 39 section 2).

        Every harness names its file after itself, in capitals. It counts also while the plugin of
        that harness is not installed, because a person wrote it."""
        from vector_trading.services.bots.layout import (
            LEGACY_AGENT_FILE,
            is_generated_copy,
            split_agents,
        )
        from vector_trading.services.bots.paths import AGENTS_FILE, MEMORY_INDEX_FILE, SOUL_FILE

        found: dict[str, str | None] = {}
        own = {AGENTS_FILE, SOUL_FILE, MEMORY_INDEX_FILE, LEGACY_AGENT_FILE}
        others = sorted(
            path.name
            for path in directory.glob("*.md")
            if _HARNESS_FILE.fullmatch(path.name) and path.name not in own
        )
        for file in (AGENTS_FILE, *others):
            try:
                raw = (directory / file).read_bytes()
            except OSError:
                continue
            if file == AGENTS_FILE:
                found[file] = split_agents(raw.decode("utf-8", errors="replace"))[0].rstrip("\n")
            elif not is_generated_copy(raw):
                found[file] = hashlib.sha256(raw).hexdigest()
        return found

    def _print(self, directory: Path) -> str:
        """The hash of every file in a folder of an agent."""
        digest = hashlib.sha256()
        for path in sorted(path for path in directory.rglob("*") if path.is_file()):
            digest.update(f"{path.relative_to(self.root)}\0{_hash(path)}\0".encode())
        return digest.hexdigest()

    def agent_print(self, name: str) -> str:
        """The hash of everything in an agent's folder."""
        return self._print(self.root / name)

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
        return _mark(found["created_at"], _settings(found))

    def as_made(self, item: Mapping[str, Any], mark: str, manifest: Mapping[str, Any]) -> bool:
        """Whether an item with the mark ``mark`` is as the setup left it.

        A setup of an earlier version recorded only when an agent or schedule was created. Such an
        agent is unchanged when its whole folder is and it is in the department of the manifest;
        such a schedule when it is what a setup adds today. Any other counts as changed."""
        if mark == item["mark"]:
            return True
        if item["kind"] not in ("agent", "schedule") or mark.partition(" ")[0] != item["mark"]:
            return False
        row = next(row for row in manifest[f"{item['kind']}s"] if row["id"] == item["id"])
        if item["kind"] == "schedule":
            return self._is_from_manifest(row)
        unchanged = item["print"] is not None and item["print"] == self.agent_print(item["id"])
        home = self.departments().department_of(item["id"])[0]
        return unchanged and bool(home == row["department"])

    def _is_from_manifest(self, row: Mapping[str, Any]) -> bool:
        from vector_trading.services.bots.schedule_store import ScheduleStore
        from vector_trading.services.bots.triggers import TriggerInput

        store = ScheduleStore(self.settings.home, self.clock)
        made = store.add(
            row["agent"], row["id"], name=row["name"], prompt=row["prompt"],
            trigger=TriggerInput(cron=row["cron"], tz="UTC"), paused=True, dry_run=True,
        )  # fmt: skip
        found = store.detail(row["agent"], row["id"])
        return all(found.get(key) == made.get(key) for key in _SCHEDULE_FIELDS)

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
    "GONE",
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
