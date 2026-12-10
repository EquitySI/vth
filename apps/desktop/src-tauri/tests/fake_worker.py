#!/usr/bin/env python3
"""A stand-in for ``vth worker --stdio`` and for one ``vth`` command, for the app's Rust tests.

Standard library only. The tests run it through a one-line ``vth`` script that passes its
arguments on, so it sees what the app passes the real command line program:

* ``worker --stdio --home DIR``: the worker. A request is one line of JSON on stdin, an answer or
  an event one line on stdout (``{"id", "envelope"}`` or ``{"id", "event"}``), and
  ``{"cancel": id}`` ends one call. End of input ends the worker.
* anything else (``ARGV... --home DIR --json|--ndjson``): one command, one answer, as the app
  spawns ``vth`` when no worker can start.

What a call does depends on its argv; ``--alpha NAME`` names the behaviour of ``backtest``:

* ``backtest --alpha fast``: answers at once. ``slow``: answers after 0.6 seconds.
* ``backtest --alpha hang``: waits until it is cancelled, then answers ``CANCELLED``.
* ``backtest --alpha die``: the whole worker exits with code 3 at once.
* a call with ``stream`` true sends ``start``, three ``progress`` events and the ``result``.

Files in ``DIR``, which the tests read: ``requests.log`` (every line the worker received, as it
came), ``starts.log`` (one line for each start). A file ``refuse-worker`` in ``DIR`` makes the
worker exit 2 at once, as an old ``vth`` without ``worker`` does; ``silent-worker`` makes it read
its input and never answer.
"""

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, TextIO

SLOW_S = 0.6


def home_of(argv: list[str]) -> Path:
    return Path(argv[argv.index("--home") + 1])


def words(argv: list[str]) -> list[str]:
    return [word for word in argv if not word.startswith("-")]


def option(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv else None


def ok(argv: list[str], **data: Any) -> dict[str, Any]:
    body = {"pid": os.getpid(), "argv": argv, "via": "worker", **data}
    return {"ok": True, "schema": "vt.fake.v1", "data": body}


def say(stream: TextIO, text: str) -> None:
    stream.write(text + "\n")
    stream.flush()


def cancelled() -> dict[str, Any]:
    error = {"code": "CANCELLED", "message": "cancelled", "details": {}}
    return {"ok": False, "schema": "vt.error.v1", "error": error}


class Worker:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.out_lock = threading.Lock()
        self.cancels: dict[str, threading.Event] = {}
        self.threads: list[threading.Thread] = []
        self.silent = (home / "silent-worker").exists()

    def log(self, name: str, text: str) -> None:
        with (self.home / name).open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    def send(self, value: dict[str, Any]) -> None:
        line = json.dumps(value) + "\n"
        with self.out_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

    def serve(self) -> int:
        for raw in sys.stdin:
            self.log("requests.log", raw.rstrip("\n"))
            if self.silent:
                continue
            try:
                value = json.loads(raw)
            except ValueError:
                self.send({"id": None, "envelope": cancelled()})
                continue
            if "cancel" in value:
                event = self.cancels.get(value["cancel"])
                if event is not None:
                    event.set()
                continue
            self.accept(value)
        for event in list(self.cancels.values()):  # the app is gone: nothing may hang on
            event.set()
        for thread in self.threads:
            thread.join()
        return 0

    def accept(self, request: dict[str, Any]) -> None:
        call_id = request["id"]
        self.cancels[call_id] = threading.Event()
        thread = threading.Thread(target=self.run, args=(request,), daemon=True)
        self.threads.append(thread)
        thread.start()

    def run(self, request: dict[str, Any]) -> None:
        call_id, argv, stream = request["id"], request["argv"], request["stream"]
        alpha = option(argv, "--alpha")
        if alpha == "die":
            os._exit(3)
        if stream:
            command = " ".join(words(argv)[:2])
            self.send({"id": call_id, "event": {"event": "start", "command": command}})
        if alpha == "slow":
            time.sleep(SLOW_S)
        envelope = ok(argv, alpha=alpha)
        if alpha == "hang":
            self.cancels[call_id].wait()
            envelope = cancelled()
        elif stream:
            for step in (1, 2, 3):
                self.send({"id": call_id, "event": {"event": "progress", "step": step}})
        self.cancels.pop(call_id, None)  # the id is free before the answer
        if stream:
            if envelope["ok"] is False:
                self.send({"id": call_id, "event": {"event": "cancelled", "message": "cancelled"}})
            name = "result" if envelope["ok"] else "error"
            self.send({"id": call_id, "event": {"event": name, **envelope}})
        else:
            self.send({"id": call_id, "envelope": envelope})


def worker(argv: list[str]) -> int:
    home = home_of(argv)
    me = Worker(home)
    me.log("starts.log", f"{os.getpid()}")
    say(sys.stderr, f"fake worker: pid {os.getpid()}")
    if (home / "refuse-worker").exists():
        say(sys.stderr, "Error: no such command 'worker'")
        return 2
    return me.serve()


def one_command(argv: list[str]) -> int:
    """What the app's spawn path reads: an envelope with ``--json``, events with ``--ndjson``."""
    body = ok(argv, via="spawn")
    if argv[-1] == "--ndjson":
        say(sys.stdout, json.dumps({"event": "start", "command": "x"}))
        say(sys.stdout, json.dumps({"event": "result", **body}))
    else:
        say(sys.stdout, json.dumps(body))
    return 0


def main(argv: list[str]) -> int:
    if argv[:2] == ["worker", "--stdio"]:
        return worker(argv)
    return one_command(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
