"""Runs the real ``ConnectorService.submit`` in several processes on one home, where any of them can stop,
die or wait between any two steps, for the rules SEND-R1 to SEND-R3. The tests and the recorder share it.

A process stops before each step it takes with something the others can see: the lock of the account, the
halt file, the send journal, its ``fsync``, the venue, the audit row. ``World`` lets one of them take one
step at a time, kills it, cuts the power, halts the account or lets time pass. Every step is wrapped from
here; the product code is not changed for this, and the files are real.

A process is one of two kinds. In the drawn stories it is a thread, and a death is raised out of the step
at which it waits: fast enough for 100,000 orders. ``World(killed=True)`` forks a process for each and
kills it with SIGKILL: the recorded runs are made like this. Both take the same steps.

``World`` keeps its own account of what is on disk and what the venue got. It judges each step by that
account and never by what the service says of itself. What breaks a rule goes to ``wrong``.

An order whose line did not surely reach the disk never leaves, and still counts as sent (SEND-R5): the
audit says so. ``doubts`` holds those ids. The model has no such row, only less knowledge: there the line
alone holds the id. So the recorded runs do not show it.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import stat
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, ClassVar, NoReturn

import pytest

from logic.caps_cases import CREDS, DAY, MEMORY, SYMBOL, TARGET, Venue
from vector_trading.connectors import account_files
from vector_trading.connectors import service as service_module
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import (
    ConnectorError,
    OrderRejected,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import OrderAck, OrderStatus
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import AccountRef, ConnectorService, OrderAudit
from vector_trading.services.bots._lock import FileLock

Event = dict[str, Any]
#: Where a process stops, in the order of a submit that is sent.
STEPS = (
    "take",
    "look",
    "count",
    "look",
    "read",
    "line",
    "sync",
    "folder",
    "submit",
    "row",
    "leave",
)
#: How a venue fails. A new error each time: one that is raised again keeps every frame it passed.
ANSWERS: dict[str, Callable[[], ConnectorError]] = {
    "refused": lambda: OrderRejected("the venue refused the order"),
    "timed out": lambda: VenueUnavailable("no answer in time"),
    "unknown": lambda: UnknownOrderState("nobody knows", client_order_id="?"),
}
SAID = {
    "CONNECTOR_RATE_LIMITED": "busy",
    "CONNECTOR_HALTED": "halted",
    "CONNECTOR_CONFIG": "journal",
    "CONNECTOR_SEND_JOURNAL_MISSING": "missing",
    "ORDER_UNKNOWN": "unknown",
    "ORDER_DUPLICATE": "other",
}
WAIT = 30.0


class Died(BaseException):
    """The process is gone: nothing after this moment runs."""


class Inside(threading.local):
    """The process whose code runs here; ``None`` in the test itself."""

    worker: Worker | None = None


HERE = Inside()


def order_of(number: int, other: bool = False) -> dict[str, str]:
    """The order of an id; ``other`` is another order under the same id."""
    order = {"client_order_id": f"p-{number:04d}", "symbol": SYMBOL, "side": "BUY", "type": "LIMIT"}
    return order | {"qty": "2" if other else "1", "limit_price": "10"}


def number_of(order_id: str) -> int:
    return int(order_id.removeprefix("p-"))


# -- the steps: what the service sees instead of the lock, the files and the venue --------------------


class SeenPath(type(Path())):  # type: ignore[misc]
    """The halt file as ``submit`` reads it."""

    def exists(self, **kwargs: Any) -> bool:
        worker = HERE.worker
        if worker is None:
            return bool(super().exists(**kwargs))
        worker.step("look")
        found = bool(super().exists(**kwargs))
        worker.looks += 1
        worker.note("look", last=worker.looks == 2, halted=found)
        return found


class SeenLock(FileLock):
    def try_acquire(self) -> bool:
        worker = HERE.worker
        if worker is None:
            return super().try_acquire()
        worker.step("take")
        taken = super().try_acquire()
        if taken:
            worker.note("take")
        return taken

    def release(self) -> None:
        worker = HERE.worker
        try:
            if worker is not None and self.held and not worker.dead:
                worker.step("leave")
                worker.note("leave")
        finally:
            super().release()  # the system frees the lock of a dead process


class StepVenue(Venue):
    """The venue takes the order when the world says so, and answers what the world says."""

    async def submit(self, order: Any) -> Any:
        worker = HERE.worker
        assert worker is not None
        number = number_of(order.client_order_id)
        reply = worker.step("submit", id=number)
        worker.note("submit", id=number)
        worker.sent = True
        if worker.booked:
            return await super().submit(order)
        if reply["answer"] in ANSWERS:
            raise ANSWERS[reply["answer"]]()
        name, at = f"venue-{reply['ack']}", self.now()
        return OrderAck(order.client_order_id, name, OrderStatus.NEW, at, duplicate=False)


@contextmanager
def steps() -> Iterator[None]:
    """Puts the steps in place of the real calls. Outside a worker each one is the real call."""
    halt_path, write = ConnectorService.halt_path, OrderAudit.write
    read, reserve = SendJournal.read, SendJournal.reserve
    os_write = os.write

    def seen_halt_path(self: ConnectorService, ref: AccountRef) -> Path:
        path = halt_path(self, ref)
        return path if HERE.worker is None else SeenPath(path)

    def seen_read(self: SendJournal) -> Any:
        worker = HERE.worker
        if worker is None:
            return read(self)
        worker.reads += 1
        name = "count" if worker.reads == 1 else "read"
        worker.step(name)
        worker.note(name)
        return read(self)

    def seen_reserve(self: SendJournal, *args: Any) -> None:
        worker = HERE.worker
        if worker is None:
            return reserve(self, *args)
        worker.reserving = True
        try:
            return reserve(self, *args)
        finally:
            worker.reserving = False

    def seen_write(descriptor: int, data: Any) -> int:
        worker = HERE.worker
        if worker is None or not worker.reserving:
            return os_write(descriptor, data)
        if worker.step("line")["cut"]:
            os_write(descriptor, bytes(data)[: len(data) // 2])
            worker.die()
        written = os_write(descriptor, data)
        worker.note("line")
        return written

    def seen_fsync(descriptor: int) -> None:
        worker = HERE.worker
        if worker is None or not worker.reserving:
            return None  # nothing here depends on it: a power cut asks the world what is on disk
        name = "folder" if stat.S_ISDIR(os.fstat(descriptor).st_mode) else "sync"
        if worker.step(name)["fails"]:
            raise OSError("the disk is full")
        worker.note(name)
        return None

    def seen_row(self: OrderAudit, **row: Any) -> None:
        worker = HERE.worker
        if worker is None:
            return write(self, **row)
        worker.step("row")
        write(self, **row)
        if row["sent"] and not worker.sent:
            worker.note("doubt")
        elif row["sent"]:
            worker.note("row", said="error" if row.get("error") is not None else "acked")
        return None

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ConnectorService, "halt_path", seen_halt_path)
        patch.setattr(SendJournal, "read", seen_read)
        patch.setattr(SendJournal, "reserve", seen_reserve)
        patch.setattr(OrderAudit, "write", seen_row)
        patch.setattr(os, "write", seen_write)
        patch.setattr(os, "fsync", seen_fsync)
        patch.setattr(service_module, "FileLock", SeenLock)
        patch.setattr(service_module, "_LOCK_POLL_SECONDS", 0)
        yield


# -- a process ---------------------------------------------------------------------------------------


class Worker:
    """A process that runs the service. It goes one step at a time, when the world says so."""

    def __init__(self, world: World, number: int) -> None:
        self.world, self.number, self.booked = world, number, world.booked
        self.dead = self.reserving = self.sent = False
        self.looks = self.reads = 0
        self.now = 0.0
        self.notes: list[Event] = []

    # in the process itself

    def step(self, name: str, **more: Any) -> Event:
        """Stand here until the world lets the process go on."""
        if self.dead:
            raise Died
        reply = self.meet({"at": name, "notes": self.notes, **more})
        self.notes = []
        self.now = reply["now"]
        return reply

    def note(self, event: str, **more: Any) -> None:
        self.notes.append({"event": event, "process": self.number, **more})

    def serve(self, loop: asyncio.AbstractEventLoop) -> None:
        """One life: submit each order it is given, until there is none."""
        self.dead = self.reserving = False
        service = self.world.service(lambda: self.now)
        told: Event = {"notes": []}
        while (given := self.meet({"at": None, **told}))["order"] is not None:
            self.looks = self.reads = 0
            self.sent, self.now, HERE.worker = False, given["now"], self
            said, ack = "", 0
            try:
                done = loop.run_until_complete(
                    service.submit(TARGET, given["order"], dry_run=False)
                )
                said = "duplicate" if done["ack"]["duplicate"] else "acked"
                ack = int(done["ack"]["venue_order_id"].rpartition("-")[2])
            except ConnectorError as error:
                said = "error" if self.sent else SAID.get(error.code, error.code)
            finally:
                HERE.worker = None
            told, self.notes = {"notes": self.notes, "said": said, "ack": ack}, []

    def meet(self, message: Event) -> Event:
        """Tell the world where the process stands, and wait for its word."""
        raise NotImplementedError

    def die(self) -> NoReturn:
        """The process ends itself in the middle of a step."""
        raise NotImplementedError

    # for the world

    def begin(self) -> Event:
        """Start the process; it stands without an order."""
        raise NotImplementedError

    def go(self, reply: Event) -> Event | None:
        """Let it take its step. ``None``: it died in it."""
        raise NotImplementedError

    def kill(self) -> None:
        """It dies where it stands, and a new one begins."""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class Thread(Worker):
    """A process of the drawn stories. A death is raised out of the step at which it stands."""

    def __init__(self, world: World, number: int) -> None:
        super().__init__(world, number)
        self.mine, self.theirs = threading.Semaphore(0), threading.Semaphore(0)
        self.message: Event = {}
        self.reply: Event = {}
        self.thread = threading.Thread(target=self.live, daemon=True)

    def live(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            while True:
                try:
                    self.serve(loop)
                    return
                except Died:
                    HERE.worker = None
        except BaseException as error:
            self.message = {"failed": repr(error)}
            raise
        finally:
            loop.close()
            self.theirs.release()

    def meet(self, message: Event) -> Event:
        self.message = message
        self.theirs.release()
        self.mine.acquire()
        if self.dead:
            raise Died
        return self.reply

    def die(self) -> NoReturn:
        self.dead, self.notes = True, []
        raise Died

    def heard(self) -> Event:
        assert self.theirs.acquire(timeout=100), "the process hangs"
        assert "failed" not in self.message, self.message
        return self.message

    def begin(self) -> Event:
        self.thread.start()
        return self.heard()

    def go(self, reply: Event) -> Event | None:
        self.reply = reply
        self.mine.release()
        message = self.heard()
        return None if reply["cut"] else message

    def kill(self) -> None:
        self.dead, self.notes = True, []
        self.mine.release()
        self.heard()

    def close(self) -> None:
        self.go(self.world.word(order=None))
        self.thread.join()


class Forked(Worker):
    """A process of the recorded runs. It is a real one, and SIGKILL ends it."""

    pid = 0

    def begin(self) -> Event:
        there, mine = os.pipe()
        theirs, back = os.pipe()
        self.pid = os.fork()
        if self.pid == 0:
            os.close(there)
            os.close(back)
            self.talk(mine, theirs)
            code = 1
            try:
                self.serve(asyncio.new_event_loop())
                code = 0
            finally:
                os._exit(code)
        os.close(mine)
        os.close(theirs)
        self.talk(back, there)
        message = self.heard()
        assert message is not None, "the process did not start"
        return message

    def talk(self, out: int, back: int) -> None:
        self.says = os.fdopen(out, "w", buffering=1)
        self.hears = os.fdopen(back)

    def meet(self, message: Event) -> Event:
        self.says.write(json.dumps(message) + "\n")
        return dict(json.loads(self.hears.readline()))

    def die(self) -> NoReturn:
        os.kill(os.getpid(), signal.SIGKILL)
        raise AssertionError("it lives")

    def heard(self) -> Event | None:
        line = self.hears.readline()
        return dict(json.loads(line)) if line else None

    def go(self, reply: Event) -> Event | None:
        self.says.write(json.dumps(reply) + "\n")
        message = self.heard()
        if message is None:
            self.bury(signal.SIGKILL)
            self.begin()
        return message

    def bury(self, by: int) -> None:
        _, status = os.waitpid(self.pid, 0)
        assert os.waitstatus_to_exitcode(status) == -by, "the process ended by itself"
        self.pid = 0
        self.says.close()
        self.hears.close()

    def kill(self) -> None:
        os.kill(self.pid, signal.SIGKILL)
        self.bury(signal.SIGKILL)
        self.begin()

    def close(self) -> None:
        self.says.write(json.dumps(self.world.word(order=None)) + "\n")
        assert self.heard() is None
        self.bury(0)


# -- the world ---------------------------------------------------------------------------------------


class Submit:
    """What the world knows of the submit of one process."""

    def __init__(self) -> None:
        self.at: str | None = None  # the step before which it stands; ``None``: it has no order
        self.id = 0
        self.other = False
        self.since = 0.0
        self.clear = False  # it is past its last read of the halt file, and was not halted
        self.sent = False
        self.late = False  # it got the lock after more than 30 s
        self.want: str | None = None  # the answer that the rules ask for, once they say


class World:
    """A home, a venue, a disk that may lose what was not synced, and a person who halts the account."""

    def __init__(self, processes: int = 2, *, killed: bool = False, booked: bool = False) -> None:
        self.booked = booked  # the venue is the core's fake with its own book on disk
        self.home = Path(tempfile.mkdtemp(prefix="vth-send-", dir=MEMORY))
        self.store = MemoryStore()
        self.venue = type("Booked", (BookVenue,), {"home": self.home}) if booked else StepVenue
        admin = self.service(lambda: 0.0)
        limits = {"caps_currency": "USDT", "max_order_value": "1000"}
        admin.add_account(TARGET, environment="sandbox", fields=CREDS, **limits)
        asyncio.run(admin.auth(TARGET))
        self.journal = admin.send_journal(TARGET).path
        self.audit = admin.audit(TARGET).path
        self.lock = account_files.lock_file(admin.root, "fake", "main")
        self.halt_file = admin.halt_path(AccountRef.parse(TARGET))
        self.reset()
        kind = Forked if killed else Thread
        self.workers = {number: kind(self, number) for number in range(1, processes + 1)}
        for worker in self.workers.values():
            worker.begin()

    def service(self, monotonic: Callable[[], float]) -> ConnectorService:
        return ConnectorService(
            self.home,
            store=self.store,
            clock=lambda: DAY,
            monotonic=monotonic,
            connectors={"fake": self.venue},
            order_proof=lambda connector_id, cls: None,
            lock_wait=WAIT,
        )

    def reset(self) -> None:
        """An account that never sent an order, for the next story."""
        for path in (self.journal, self.audit, self.halt_file):
            path.unlink(missing_ok=True)
        self.now = 0.0
        self.events: list[Event] = []
        self.wrong: list[str] = []
        self.submits: dict[int, Submit] = {}
        self.sent: Counter[int] = Counter()
        self.asked = 0
        self.lines: dict[int, str] = {}  # id -> written or synced
        self.rows: dict[int, str] = {}  # id -> acked or error, what the audit holds of its send
        self.doubts: set[int] = set()  # ids that count as sent in the audit and never left
        self.acks: dict[int, int] = {}
        self.contents: dict[int, bool] = {}
        self.synced = self.kept = 0  # bytes of the journal and of the audit that a power cut leaves
        self.named = False  # the folder was synced: a power cut leaves the journal its name
        self.torn = self.halted = False
        self.away: bytes | None = None  # the journal, when somebody deleted it
        self.lates = 0
        self.past: set[int] = set()
        self.inside: set[int] = set()

    def close(self) -> None:
        self.power(lost=False, half=False)  # who has an order still ends
        for worker in self.workers.values():
            worker.close()
        shutil.rmtree(self.home, ignore_errors=True)

    @property
    def requests(self) -> list[str]:
        """The ids that reached the venue which keeps its book, one for each request."""
        path = self.home / "requests"
        return path.read_text("utf-8").split() if path.exists() else []

    def log(self, event: str, **more: Any) -> None:
        self.events.append({"event": event, **more})

    def breaks(self, rule: str, text: str) -> None:
        self.wrong.append(f"{rule}: {text}")

    def word(self, **more: Any) -> Event:
        plain = {"now": self.now, "order": None, "cut": False, "fails": False, "answer": "acked"}
        return plain | more

    def of(self, process: int) -> Submit:
        return self.submits.setdefault(process, Submit())

    # what happens

    def ask(self, process: int, number: int, *, other: bool = False) -> None:
        """An idle process is given an order; it stands before the lock then."""
        assert self.of(process).at is None, "it has an order"
        self.submits[process] = one = Submit()
        one.id, one.other, one.since = number, other, self.now
        self.asked += 1
        self.log("ask", process=process, id=number)
        self.take_in(process, self.workers[process].go(self.word(order=order_of(number, other))))

    def go(self, process: int, *, answer: str = "acked", fails: bool = False) -> None:
        """A process takes the step before which it stands."""
        one = self.of(process)
        if one.at == "submit":
            self.handed(process)
        word = self.word(answer=answer, fails=fails, ack=self.sent.total())
        if one.at in ("sync", "folder") and fails:
            one.want = "journal"
            self.log("fails", process=process)
        self.take_in(process, self.workers[process].go(word))

    def finish(self, process: int, answer: str = "acked", before: str = "") -> bool:
        """The process goes on until its submit is over, or the lock it needs is taken, or a rule
        breaks, or it stands before that step: then ``True``."""
        while (at := self.of(process).at) is not None and at != before and not self.wrong:
            if at == "take" and self.inside:
                return False
            self.go(process, answer=answer)
        return at is not None and at == before

    def take_in(self, process: int, message: Event | None) -> None:
        """What the process did in its step, and where it stands now."""
        assert message is not None
        for note in message["notes"]:
            if note["event"] != "doubt":
                self.events.append(note)
            self.did(process, note)
        one = self.of(process)
        one.at = message["at"]
        if "said" in message:
            self.told(process, message["said"], message["ack"])

    def kill(self, process: int, *, cut: bool = False) -> None:
        """SIGKILL; with ``cut`` in the middle of the journal line."""
        worker, one = self.workers[process], self.of(process)
        if cut:
            assert one.at == "line"
            assert worker.go(self.word(cut=True)) is None
            self.torn = True
        else:
            worker.kill()
        self.log("crash", process=process, cut=cut)
        self.gone(process)

    def gone(self, process: int) -> None:
        self.submits[process] = Submit()
        self.inside.discard(process)
        self.past.discard(process)

    def power(self, *, lost: bool, half: bool) -> None:
        """Every process dies. ``lost``: what was not synced is gone, or with ``half`` a part of it.
        A journal whose folder was not synced is gone as a whole."""
        busy = [process for process in self.workers if self.of(process).at is not None]
        for process in busy:
            self.workers[process].kill()
            self.gone(process)
        lost = lost and self.away is None
        if lost and not self.named:
            self.synced, self.lines = 0, dict.fromkeys(self.lines, "written")
        written = self.journal.stat().st_size if self.journal.exists() else 0
        half = half and lost and self.named and written > self.synced and not self.torn
        if lost and written > self.synced:
            first = self.journal.read_bytes()[self.synced :].split(b"\n")[0]
            keep = self.synced + (len(first) // 2 if half else 0)
            os.truncate(self.journal, keep)
            if keep == 0:
                self.journal.unlink()
            self.lines = {number: at for number, at in self.lines.items() if at == "synced"}
            self.torn = half
        if lost:
            self.named = self.synced > 0
            self.cut_audit()
        self.log("power", lost=lost, half=half, left=sorted(self.rows))

    def cut_audit(self) -> None:
        """Nothing syncs the audit: it keeps what it had after the last power cut."""
        if self.audit.exists():
            os.truncate(self.audit, min(self.kept, self.audit.stat().st_size))
            self.kept = self.audit.stat().st_size
        data = self.audit.read_bytes() if self.audit.exists() else b""
        held = [json.loads(line) for line in data.splitlines()]
        left = {number_of(row["client_order_id"]) for row in held if row["sent"]}
        self.rows = {number: said for number, said in self.rows.items() if number in left}
        self.doubts &= left

    def halt(self) -> None:
        account_files.write_halt(self.halt_file.parent, "fake", "main", "", "")
        self.halted, self.lates = True, 0
        self.past = {process for process, one in self.submits.items() if one.clear and not one.sent}
        self.log("halt")

    def resume(self) -> None:
        self.halt_file.unlink()
        self.halted, self.past = False, set()
        self.log("resume")

    def wait(self, seconds: float) -> None:
        self.now += seconds

    @property
    def idle(self) -> bool:
        return all(self.of(process).at is None for process in self.workers)

    def repair(self) -> None:
        """A person cuts the partial line off the journal (Spec 33 section 5.6)."""
        data = self.journal.read_bytes()
        whole = data[: data.rfind(b"\n") + 1]
        self.journal.write_bytes(whole)
        self.torn, self.synced, self.named = False, len(whole), True
        self.lines = dict.fromkeys(self.lines, "synced")
        self.log("repair")

    def delete(self) -> None:
        """Somebody deletes the journal of an account whose audit shows each send."""
        self.away = self.journal.read_bytes()
        self.journal.unlink()
        self.taken, self.lines = self.lines, {}
        self.log("delete")

    def restore(self) -> None:
        assert self.away is not None
        self.journal.write_bytes(self.away)
        self.synced, self.lines, self.away = len(self.away), self.taken, None
        self.named = True
        self.log("restore")

    @property
    def can_delete(self) -> bool:
        known = all(number in self.rows for number in self.sent)
        return self.idle and self.journal.exists() and not self.torn and bool(self.rows) and known

    # what the rules say of it

    def did(self, process: int, note: Event) -> None:
        one, event = self.of(process), note["event"]
        if event == "take":
            self.inside.add(process)
            one.late = self.now - one.since > WAIT
            if len(self.inside) > 1:
                self.breaks("SEND-R3", f"the processes {self.inside} have the account at once")
        elif event == "look":
            if note["halted"] != self.halted:
                self.breaks("SEND-R2", f"process {process} read the halt file wrong: {note}")
            one.clear = note["last"] and not note["halted"]
            one.want = "halted" if note["halted"] else one.want
        elif event == "count":
            one.want = "journal" if self.torn else one.want
        elif event == "read":
            one.want = self.answer(one)
        elif event == "line":
            self.lines[one.id], self.contents[one.id] = "written", one.other
        elif event == "sync":
            self.lines = dict.fromkeys(self.lines, "synced")
            self.synced = self.journal.stat().st_size
        elif event == "folder":
            self.named = True
        elif event == "row":
            self.rows[one.id] = note["said"]
        elif event == "doubt":
            self.doubts.add(one.id)
            if one.want != "journal":
                self.breaks(
                    "SEND-R5", f"the id {one.id} counts as sent, and nothing stopped its line"
                )
        elif event == "leave":
            self.inside.discard(process)

    def answer(self, one: Submit) -> str:
        """SEND-R1: what a submit that got so far must be told."""
        if self.torn:
            return "journal"
        if one.id in self.lines or one.id in self.rows or one.id in self.doubts:
            if self.contents[one.id] != one.other:
                return "other"
            return "duplicate" if self.rows.get(one.id) == "acked" else "unknown"
        return "missing" if (self.rows or self.doubts) and not self.lines else "sends"

    def handed(self, process: int) -> None:
        """The order leaves now."""
        one = self.of(process)
        name = f"process {process} sends the id {one.id}"
        data = self.journal.read_bytes()[: self.synced] if self.journal.exists() else b""
        if f'"{order_of(one.id)["client_order_id"]}"'.encode() not in data:
            self.breaks("SEND-R1", f"{name}, and its line is not on disk")
        if self.sent[one.id]:
            self.breaks("SEND-R1", f"{name}, which the venue has")
        if not self.named:
            self.breaks("SEND-R1", f"{name}, and the folder of its journal is not synced")
        if self.torn:
            self.breaks("SEND-R1", f"{name} with a torn journal")
        if self.halted:
            self.lates += 1
            if process not in self.past:
                self.breaks("SEND-R2", f"{name}, and the account was halted before its last look")
            if self.lates > 1:
                self.breaks("SEND-R2", f"{name}, the second order after the halt")
        if one.late:
            self.breaks("SEND-R3", f"{name} after a wait of more than {WAIT} s")
        other = FileLock(self.lock)
        if other.try_acquire():
            other.release()
            self.breaks("SEND-R3", f"{name} without the lock of the account")
        self.sent[one.id] += 1
        one.sent = True
        self.acks.setdefault(one.id, self.sent.total())

    def told(self, process: int, said: str, ack: int) -> None:
        """The answer of a submit is the one the rules ask for."""
        one = self.of(process)
        want = one.want
        if want is None:
            waited = self.now - one.since
            want = "busy" if waited >= WAIT else "no refusal before 30 s"
        if want == "sends":
            want = self.rows.get(one.id, "a row in the audit") if one.sent else "a send"
        rule = {"busy": "SEND-R3", "halted": "SEND-R2"}.get(want, "SEND-R1")
        if said != want:
            self.breaks(rule, f"process {process} was told {said} of the id {one.id}, not {want}")
        elif said in ("acked", "duplicate") and not self.booked and ack != self.acks[one.id]:
            self.breaks("SEND-R1", f"the answer of the id {one.id} is not its first one")
        self.log("told", process=process, said=said)
        self.submits[process] = Submit()


class BookVenue(StepVenue):
    """The core's fake with its book on disk, which its processes share. It keeps an id once, whatever
    it is sent, so each request is noted beside it."""

    home: ClassVar[Path]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        FakeConnector.__init__(self, *args, **kwargs | {"root": self.home})

    async def submit(self, order: Any) -> Any:
        ack = await super().submit(order)
        with (self.home / "requests").open("a", encoding="utf-8") as file:
            file.write(f"{order.client_order_id}\n")
        return ack
