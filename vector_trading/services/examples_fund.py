"""Sets up and removes the example fund of the manifest (Spec 18 sections 8.6 to 8.9).

``setup`` makes the manifest's items in fifteen steps and ``undo`` removes them in the reverse
order. Every change is one ``vth`` command in a child process (or one file this module writes), and
``examples_manifest.check_args`` refuses any command that is not the example's own: no order, no
live account, no paper session. Nothing is started: agents are created, schedules are paused.

The record of ``examples_state`` is written after every item, so a job that stops leaves what an
undo or the next setup needs. A credential is never read here: an account that needs one says so.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import CancelledError, VectorTradingError
from vector_trading.services import examples, examples_book, examples_end
from vector_trading.services import examples_manifest as manifests
from vector_trading.services import examples_state as states
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.settings import Settings

ALREADY: Final = "already there"
DEPENDENT: Final = "a step it needs did not succeed"
NO_CREDENTIALS: Final = "credentials not set on this PC"
DEMO_ONLY: Final = "demo-only mode (VT_DEMO_ONLY) adds no fake account"
NOT_OURS: Final = "there before the setup; left as it is"
CHANGED: Final = "changed since the setup; left as it is"
NOTHING: Final = "nothing of the example to remove"


class CommandFailed(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """A child command of a step ended with an error."""

    def __init__(self, error: Mapping[str, str]) -> None:
        super().__init__(error["message"])
        self.code = error["code"]


def _now(clock: states.Clock) -> str:
    return clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# -- one setup or undo ----------------------------------------------------------------------------


class Fund:
    """One job over the items of a home. ``emit`` gets every progress event, after its record is
    on disk, so a client that reads the status again never sees less than it was told."""

    def __init__(
        self,
        settings: Settings,
        store: Any,
        *,
        env: Mapping[str, str],
        job: dict[str, Any],
        emit: Callable[[dict[str, Any]], None],
        cancel: Any,
        spawn: examples.Spawn,
        clock: states.Clock,
    ) -> None:
        self.settings = settings
        self.home = settings.home
        self.env = env
        self.cancel = cancel
        self.spawn = spawn
        self.clock = clock
        self.emit = emit
        self.manifest = manifests.load()
        self.marks = states.Marks(settings, store, env, clock)
        self.state = states.read(self.home, self.manifest)
        self.state.update(
            phase=states.RUNNING[job["kind"]],
            job=job,
            steps=manifests.waiting_steps(self.manifest, job["kind"]),
            finished_at=None,
        )
        self.items = {(item["kind"], item["id"]): item for item in self.state["items"]}
        #: The items this job made or removed.
        self.changed: set[tuple[str, str]] = set()
        #: The accounts whose plugin is not installed, each with the sentence that says so.
        self.left_out: dict[str, str] = {}

    # -- the record and the events

    def save(self) -> None:
        examples._write(self.home / states.STATE_FILE, json.dumps(self.state) + "\n")

    @property
    def percent(self) -> float:
        """The share of the steps that have ended, 0 to 100."""
        return 100.0 * states.ended(self.state["steps"]) / manifests.STEP_COUNT

    def tell(self, step: dict[str, Any], items: Sequence[Mapping[str, Any]] = ()) -> None:
        self.save()
        shown = [states.public(item) for item in items]
        self.emit({"job_id": self.state["job"]["id"], "step": dict(step), "items": shown})

    def vth(self, *args: str, text: str | None = None) -> dict[str, Any]:
        """Run one command of the example and return its data."""
        manifests.check_args(args)
        outcome = self.spawn((*args, "--json", "--quiet"), text)
        if outcome.exit_code != 0:
            examples._stop_if_cancelled(self.cancel)  # a cancelled child did not fail
            raise CommandFailed(examples._error_of(outcome))
        data = examples._answer(outcome.stdout).get("data")
        return data if isinstance(data, dict) else {}

    def mark(self, item: Mapping[str, Any]) -> str | None:
        """What identifies the item in the home now; ``None`` when it is not there."""
        kind, name = item["kind"], item["id"]
        if kind == "run":
            return self.marks.run(item["ref"])
        if kind == "schedule":
            return self.marks.schedule(self._row("schedules", name)["agent"], name)
        if kind in ("strategy", "guide"):
            return self.marks.file(
                self.manifest["strategy"]["file"] if kind == "strategy" else name
            )
        found: str | None = getattr(self.marks, kind)(name)
        return found

    def _row(self, group: str, name: str, key: str = "id") -> Mapping[str, Any]:
        rows: list[Mapping[str, Any]] = self.manifest[group]
        return next(row for row in rows if row[key] == name)

    def run(
        self, step_of: Callable[[int], tuple[list[dict[str, Any]], Callable[..., None]]]
    ) -> None:
        """The fifteen steps: each one's items through its action, then the step's own end."""
        for step in self.state["steps"]:
            examples._stop_if_cancelled(self.cancel)
            items, action = step_of(step["index"])
            step["state"] = "running"
            self.tell(step)
            for item in items:
                examples._stop_if_cancelled(self.cancel)
                self._act(action, item)
                if item is not items[-1]:
                    self.tell(step, [item])
            step.update(self._end(items))
            self.tell(step, items)

    def _act(self, action: Callable[..., None], item: dict[str, Any]) -> None:
        item["error"] = None
        try:
            action(item)
        except CancelledError:
            raise
        except (OSError, VectorTradingError) as exc:
            code = "CONFIG_ERROR" if isinstance(exc, OSError) else str(exc.code)
            message = str(exc)[: examples._ERROR_LIMIT]
            item.update(state="failed", reason=None, error={"code": code, "message": message})

    def _end(self, items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """The state of a step from its items."""

        def end(state: str, reason: str | None = None, error: Any = None) -> dict[str, Any]:
            return {"state": state, "reason": reason, "error": error}

        failed = [item for item in items if item["state"] == "failed"]
        if failed:
            return end("failed", error=failed[0]["error"])
        out = [f"{i['id']}: {self.left_out[i['id']]}" for i in items if i["id"] in self.left_out]
        secrets = [item["id"] for item in items if item["state"] == "needs_secret"]
        if secrets:
            word = "account needs" if len(items) == 1 else "accounts need"
            needs = f"{len(secrets)} of {len(items)} {word} a secret: {', '.join(secrets)}"
            return end("needs_secret", "; ".join([needs, *out]))
        if out:  # an account was left out: the step is not done, whatever else it made
            return end("skipped", "; ".join(out))
        blocked = any(item["reason"] == DEPENDENT for item in items)
        if blocked:
            return end("skipped", DEPENDENT)
        done = any((item["kind"], item["id"]) in self.changed for item in items)
        if self.state["job"]["kind"] != "undo":
            return end("done") if done else end("skipped", ALREADY)
        reasons = {item["reason"] for item in items}
        if not done and len(reasons) < 2:
            return end("skipped", next(iter(reasons), None) or NOTHING)
        left = [f"{item['id']}: {item['reason']}" for item in items if item["reason"]]
        return end("done" if done else "skipped", "; ".join(left) or None)

    # -- setup

    def make(self, item: dict[str, Any]) -> None:
        """Make one item unless the home has it already."""
        before = self.mark(item)
        if before is not None:
            self._check_changed(item, before)
            repair = item["state"] == "failed" and item["owned"]
            item.update(state="skipped", reason=ALREADY, mark=before)
            if repair and item["kind"] == "agent":
                self._lead(item)
            self._ask_code(item)
            return
        item.update(states.GONE)  # its last state says nothing about this run
        if not all(self.items[need]["mark"] for need in self._needs(item)):
            item.update(state="waiting", reason=DEPENDENT)
            return
        reused = False
        try:
            reused = bool(getattr(self, f"_make_{item['kind']}")(item))
        finally:  # a command that failed or was cancelled may have made it
            after = self.mark(item)
            item.update(mark=after, owned=after is not None and not reused)
        if item["state"] in ("needs_secret", "skipped"):
            return
        if after is None:
            raise CommandFailed({"code": "INTERNAL", "message": f"{item['id']} was not made"})
        if reused:
            item.update(state="skipped", reason=ALREADY)
            return
        self.changed.add((item["kind"], item["id"]))
        item.update(state="done", reason=None)
        self._ask_code(item)

    def _needs(self, item: Mapping[str, Any]) -> list[tuple[str, str]]:
        """The items one item is made from."""
        kind = item["kind"]
        if kind == "agent":
            return [("department", self._row("agents", item["id"])["department"])]
        if kind == "schedule":
            return [("agent", self._row("schedules", item["id"])["agent"])]
        if kind != "run":
            return []
        run = self._row("runs", item["id"])
        data = [("dataset", row["id"]) for row in self.manifest["datasets"]]
        if "book" in run:
            strategy = self.manifest["strategy"]
            return [
                *data,
                ("strategy", strategy["name"]),
                *(("alpha", name) for name in strategy["alphas"]),
            ]
        return [*data, ("alpha", run["args"][run["args"].index("-a") + 1])]

    def _make_alpha(self, item: Mapping[str, Any]) -> None:
        examples.copy_demo_alphas(self.settings.alphas_dir, (item["id"],))

    def _make_dataset(self, item: Mapping[str, Any]) -> None:
        self.vth("data", "download", "--id", item["id"], *self._row("datasets", item["id"])["args"])

    def _make_run(self, item: dict[str, Any]) -> bool:
        run = self._row("runs", item["id"])
        examples_book.copy_profiles(self.settings, examples.PROFILE)
        if "book" in run:
            book = json.dumps(self.manifest["strategy"]["book"], separators=(",", ":"))
            data = self.vth("backtest", "--book-json", book)
        else:
            data = self.vth(*run["args"])
        item["ref"] = str(data["run_id"]) if data.get("run_id") else None
        return bool(data.get("reused"))

    def _make_strategy(self, item: Mapping[str, Any]) -> None:
        import yaml

        strategy = self.manifest["strategy"]
        text = yaml.safe_dump({"book": strategy["book"]}, sort_keys=False)
        head = f"# The example book {item['id']}: vth backtest --book <this file>\n"
        self._new_file(strategy["file"], head + text)

    def _make_department(self, item: Mapping[str, Any]) -> None:
        row = self._row("departments", item["id"])
        self.vth(
            "departments", "create", row["id"], "--name", row["name"],
            "--description", row["description"],
        )  # fmt: skip

    def _make_agent(self, item: dict[str, Any]) -> None:
        row = self._row("agents", item["id"])
        self.vth(
            "bots", "create", row["id"], "--name", row["name"],
            "--department", row["department"], "--template", row["template"],
        )  # fmt: skip
        self._lead(item)

    def _lead(self, item: Mapping[str, Any]) -> None:
        """Make the agent the head the manifest names, in a department the setup made."""
        row = self._row("agents", item["id"])["department"]
        head = self._row("departments", row)["head"]
        if head == item["id"] and self.items["department", row]["owned"]:
            self.vth("departments", "edit", row, "--head", head)

    def _make_schedule(self, item: dict[str, Any]) -> None:
        row = self._row("schedules", item["id"])
        if not self.items["agent", row["agent"]]["owned"]:
            item.update(state="skipped", reason=f"{row['agent']} is yours: nothing is added to it")
            return
        self.vth(
            "bots", "schedules", "add", row["agent"], row["id"], "-", "--name", row["name"],
            "--cron", row["cron"], "--tz", "UTC", "--paused",
            text=row["prompt"],
        )  # fmt: skip

    def _make_account(self, item: dict[str, Any]) -> None:
        row = self._row("accounts", item["id"], "key")
        venue, _, name = row["key"].partition(":")
        text = None
        extra: tuple[str, ...] = ()
        if venue == manifests.FAKE:
            if self.settings.demo_only:
                item.update(state="skipped", reason=DEMO_ONLY)
                return
            # The in-memory venue accepts any text: these are placeholders, not credentials.
            text = json.dumps({"api_key": "example", "api_secret": "example"})
            extra = ("--fields-file", "-")
        elif (missing := manifests.missing_plugin(venue)) is not None:
            self.left_out[row["key"]] = missing
            item.update(state="skipped", reason=missing)
            return
        elif not all(field["set"] for field in manifests.account_fields(venue, self.env)):
            item.update(state="needs_secret", reason=NO_CREDENTIALS)
            return
        self.vth(
            "connectors", "add", venue, "--account", name, "--env", "sandbox", *extra, text=text
        )

    def _ask_code(self, item: dict[str, Any]) -> None:
        """An account that is there but waits for its one-time code says so."""
        if item["kind"] != "account":
            return
        row = self._row("accounts", item["id"], "key")
        if row["needs_otp"] and not self.marks.signed_in(item["id"]):
            command = manifests.account_command(row, True)
            item.update(state="needs_otp", reason=f"asks for a one-time code: {command}")

    def _make_guide(self, item: Mapping[str, Any]) -> None:
        self._new_file(
            item["id"], states.guide(self.manifest, list(self.items.values()), self.clock())
        )

    def _new_file(self, name: str, text: str) -> None:
        with (self.home / name).open("x", encoding="utf-8") as file:
            file.write(text)

    def note_agents(self) -> None:
        """Keep what each new agent's folder holds, so an undo knows whether anyone used it."""
        for item in self.state["items"]:
            if item["kind"] == "agent" and item["owned"] and ("agent", item["id"]) in self.changed:
                item["print"] = self.marks.agent_print(item["id"])

    # -- undo

    def remove(self, item: dict[str, Any]) -> None:
        """Remove one item the setup made and nobody changed since."""
        now = self.mark(item)
        if now is None:
            item.update(states.GONE)
            return
        self._check_changed(item, now)
        if not item["owned"]:
            reason = CHANGED if item["changed"] else NOT_OURS
            item.update(state="skipped", reason=reason, mark=now)
            return
        if in_use := self._in_use(item):  # still ours: an undo after those agents are gone takes it
            item.update(state="skipped", reason=in_use)
            return
        self._remove(item)
        if self.mark(item) is not None:
            raise CommandFailed({"code": "INTERNAL", "message": f"{item['id']} is still there"})
        self.changed.add((item["kind"], item["id"]))
        item.update(states.GONE)

    def _check_changed(self, item: dict[str, Any], now: str) -> None:
        """An item of the setup that the person changed since is no longer the example's own."""
        if item["owned"] and not self.marks.as_made(item, now, self.manifest):
            item.update(owned=False, changed=True)
        elif item["reason"] == CHANGED:  # the record of an earlier version
            item["changed"] = True

    def _in_use(self, item: Mapping[str, Any]) -> str | None:
        """Why a department or an agent stays: an agent, or an example schedule, is left in it."""
        kind, name = item["kind"], item["id"]
        there: list[str] = []
        if kind == "department":
            there = self.marks.departments().get(name).members
        elif kind == "agent":
            ids = [row["id"] for row in self.manifest["schedules"] if row["agent"] == name]
            there = [one for one in ids if self.marks.schedule(name, one) is not None]
        what = "agents" if kind == "department" else "schedules"
        return f"still has {what}: {', '.join(there)}" if there else None

    def _remove(self, item: Mapping[str, Any]) -> None:
        kind, name = item["kind"], item["id"]
        if kind == "alpha":
            self.vth("alphas", "delete", name)
        elif kind == "dataset":
            self.vth("data", "delete", name)
        elif kind == "run":
            self.vth("runs", "delete", item["ref"], "--yes")
        elif kind == "department":
            self.vth("departments", "delete", name)
        elif kind == "agent":
            # An agent someone used goes to the trash; an untouched one leaves nothing behind.
            untouched = item["print"] is not None and item["print"] == self.marks.agent_print(name)
            untouched = untouched and not self.marks.has_schedule(name)
            self.vth("bots", "delete", name, *(("--purge",) if untouched else ()))
        elif kind == "schedule":
            agent = self._row("schedules", name)["agent"]
            self.vth("bots", "schedules", "delete", agent, name)
        elif kind == "account":
            self.vth("connectors", "remove", name, "--yes")
        else:
            file = self.manifest["strategy"]["file"] if kind == "strategy" else name
            (self.home / file).unlink()

    # -- the end

    def finish(self, phase: str) -> dict[str, Any]:
        self.state.update(phase=phase, finished_at=_now(self.clock))
        self.save()
        return states.document(self.state, self.manifest, False)

    def stopped(self, error: Mapping[str, str] | None) -> None:
        """Record a job that ended early: its running step goes back to waiting, or failed."""
        for step in self.state["steps"]:
            if step["state"] == "running":
                step.update(state="failed" if error else "waiting", error=error)
        self.finish("partial")


# -- the job --------------------------------------------------------------------------------------


def _busy(home: Path) -> examples.ExamplesBusy:
    """``EXAMPLES_BUSY`` with the id of the job that holds the home's lock, when it has one."""
    state = states.read(home, manifests.load())
    if state["phase"] not in states.RUNNING.values():
        return examples.ExamplesBusy("Examples are being generated already.")
    job = state["job"]
    error = examples.ExamplesBusy(f"Another {job['kind']} of the example runs: job {job['id']}.")
    error.details = {"job_id": job["id"], "kind": job["kind"]}
    return error


@contextlib.contextmanager
def _locked(home: Path) -> Iterator[None]:
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(examples.home_lock(home))
        except examples.ExamplesBusy as exc:
            raise _busy(home) from exc
        yield


def _gateway_job(registry: JobRegistry | None, cancel: Any) -> str | None:
    """The id of the job the gateway opened for this call: the one whose cancel token this is."""
    if registry is None or cancel is None:
        return None
    return next((key for key, token in dict(registry._tokens).items() if token is cancel), None)


def _run(
    kind: str,
    settings: Settings,
    store: Any,
    work: Callable[[Fund], str],
    *,
    env: Mapping[str, str],
    on_event: Callable[[dict[str, Any]], None],
    cancel: Any,
    registry: JobRegistry | None,
    spawn: examples.Spawn | None,
    clock: states.Clock,
) -> dict[str, Any]:
    """Run ``work`` as one durable job of this home, under the home's lock.

    A gateway stream has a job already; any other call opens one, so ``vth jobs`` and a client
    that loads later find it by the id every event carries."""
    with _locked(settings.home):
        command = f"examples {kind}"
        own: JobRegistry | None = None
        job_id = _gateway_job(registry, cancel)
        if job_id is None:
            own = registry or JobRegistry(settings.data_dir)
            job_id, _ = own.open(
                command=command, argv=command.split(), stdin=None, kind="stream", caller="local"
            )
            own.start(job_id, cancel)

        def emit(event: dict[str, Any]) -> None:
            if own is not None:
                own.note_progress(job_id, fund.percent)
            on_event(event)

        envelope: dict[str, Any] = {"ok": False, "error": {"code": "INTERNAL", "message": ""}}
        try:
            fund = Fund(
                settings,
                store,
                env=env,
                job={"id": job_id, "kind": kind, "started_at": _now(clock)},
                emit=emit,
                cancel=cancel,
                spawn=spawn or examples._spawner(settings, cancel),
                clock=clock,
            )
            try:
                result = fund.finish(work(fund))
            except BaseException as exc:
                code = "CANCELLED" if isinstance(exc, CancelledError) else "INTERNAL"
                error = {"code": code, "message": str(exc)[: examples._ERROR_LIMIT]}
                envelope["error"] = error
                fund.stopped(None if code == "CANCELLED" else error)
                raise
            envelope = {"ok": True, "schema": f"vt.examples.{kind}.v1", "data": result}
            return result
        finally:
            if own is not None:
                own.finish(job_id, envelope)


def setup(
    settings: Settings,
    store: Any,
    *,
    env: Mapping[str, str],
    on_event: Callable[[dict[str, Any]], None] = lambda event: None,
    cancel: Any = None,
    registry: JobRegistry | None = None,
    spawn: examples.Spawn | None = None,
    clock: states.Clock = states.utc,
) -> dict[str, Any]:
    """``vt.examples.setup.v1``: make what the home does not have yet.

    A failed item never stops the ones that do not need it. Raises ``ExamplesBusy``,
    ``ConfigError`` when the home is not writable, and ``CancelledError``."""

    def work(fund: Fund) -> str:
        def step_of(index: int) -> tuple[list[dict[str, Any]], Callable[..., None]]:
            items = [item for item in fund.state["items"] if item["step"] == index]
            return [item for item in items if item["state"] != "not_available"], fund.make

        fund.run(step_of)
        fund.note_agents()
        examples_end.alert(fund)
        return "partial" if examples_end.failed(fund.state) or fund.left_out else "set_up"

    return _run(
        "setup", settings, store, work,
        env=env, on_event=on_event, cancel=cancel, registry=registry, spawn=spawn, clock=clock,
    )  # fmt: skip


def undo(
    settings: Settings,
    store: Any,
    *,
    env: Mapping[str, str],
    on_event: Callable[[dict[str, Any]], None] = lambda event: None,
    cancel: Any = None,
    registry: JobRegistry | None = None,
    spawn: examples.Spawn | None = None,
    clock: states.Clock = states.utc,
) -> dict[str, Any]:
    """``vt.examples.undo.v1``: remove what the setup made and nobody changed, last step first."""

    def work(fund: Fund) -> str:
        def step_of(index: int) -> tuple[list[dict[str, Any]], Callable[..., None]]:
            made = manifests.STEP_COUNT + 1 - index
            items = [item for item in fund.state["items"] if item["step"] == made]
            kept = [item for item in items if item["state"] != "not_available"]
            return kept[::-1], fund.remove

        fund.run(step_of)
        if fund.changed and examples._read_record(settings.home) is None:  # `generate` reads it too
            examples_book.remove_profile(settings, examples.PROFILE)
        return "partial" if examples_end.failed(fund.state) else "undone"

    return _run(
        "undo", settings, store, work,
        env=env, on_event=on_event, cancel=cancel, registry=registry, spawn=spawn, clock=clock,
    )  # fmt: skip


__all__ = [
    "CommandFailed",
    "Fund",
    "setup",
    "undo",
]
