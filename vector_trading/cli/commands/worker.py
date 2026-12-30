"""``worker --stdio``: the desktop app's one long-lived worker (Spec 28 APP-08, D-120).

The app starts one ``vth worker --stdio`` and sends it every allow-listed command, so the data
cache of this process (Spec 27 section 12) serves every backtest while the app is open. A request
is one line of JSON on stdin and every answer one line on stdout, each carrying the request's id::

    {"id": "c_17", "argv": ["backtest", "-a", "mom"], "stdin": null, "stream": false}
    {"id": "c_17", "envelope": {...}}                 the answer of a call with stream false
    {"id": "c_17", "event": {"event": "progress"}}    stream true: each event, the result last
    {"cancel": "c_17"}                                ends that call as CANCELLED

A line that is not JSON, not an object, has no id or is too long gets ``{"id": null, "envelope":
<USAGE error>}`` and the worker goes on. Commands run on threads, at most ``max_jobs`` at once, the
others wait in order, all through the runner of the gateway (``runner.run_in_process``) and one
``runner.Shared``, so only a gateway command runs. End of input ends the worker with exit 0 after
its calls finish; a signal cancels them and exits 4.

Only the pipes of the app reach the worker: it opens no socket, no port and no file of its own.
Standard input and output are taken for the protocol and replaced, for the rest of the process
and every child it starts, by ``/dev/null`` and by standard error, so what a command prints or
a library warns never reaches the answers.
"""

import collections
import contextlib
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import IO, Annotated, Any

import typer

from vector_trading.cli import runner
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

#: The longest id a request may carry.
MAX_ID_LENGTH = 128

#: Calls that may wait for a slot, and so requests the worker holds beyond the ones running. A
#: request past it is answered ``TOO_MANY_CALLS`` and not kept.
MAX_WAITING = 256

#: Seconds the calls get to stop after a signal or a closed output before the worker exits anyway.
CANCEL_GRACE_S = 30.0

#: What a line of JSON may weigh beyond a ``data import`` body (JSON quotes and the argv).
LINE_SLACK_BYTES = 1_000_000

_POLL_S = 0.2
_DISCARD_BYTES = 1 << 16


def line_limit(max_upload_mb: int) -> int:
    """The longest request line in bytes: the largest upload the product accepts (the
    ``VT_MAX_UPLOAD_MB`` of ``data import``) as base64 inside one line, and the slack of the JSON
    around it. A longer line is refused unread beyond this many bytes."""
    upload = max_upload_mb * 1_000_000
    return (upload * 4 + 2) // 3 + LINE_SLACK_BYTES


# -- the protocol ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Request:
    """One command to run."""

    id: str
    argv: list[str]
    stdin: str | None
    stream: bool


@dataclass(frozen=True)
class Cancel:
    """The cancel of the call ``id``."""

    id: str


@dataclass(frozen=True)
class Refused:
    """A line the worker answers with a ``USAGE`` envelope; ``id`` is None when it has none."""

    id: str | None
    message: str


#: What :func:`read_line` gives for a line longer than the limit.
TOO_LONG = object()


def _usage(message: str, code: str = "USAGE", **details: str) -> dict[str, Any]:
    return runner.error_envelope({"code": code, "message": message, "details": details})


def parse(raw: bytes) -> Request | Cancel | Refused:
    """The request, cancel or refusal one line of input is."""
    import json

    try:
        value = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return Refused(None, "the line is not JSON")
    if not isinstance(value, dict):
        return Refused(None, "a request is a JSON object")
    if "cancel" in value:
        target = value["cancel"]
        if isinstance(target, str) and target:
            return Cancel(target)
        return Refused(None, "cancel needs the id of a call")
    call_id = value.get("id")
    if not isinstance(call_id, str) or not call_id:
        return Refused(None, "a request needs an id (a non-empty string)")
    if len(call_id) > MAX_ID_LENGTH:
        return Refused(None, f"an id is at most {MAX_ID_LENGTH} characters")
    argv = value.get("argv")
    if not isinstance(argv, list) or not all(isinstance(word, str) for word in argv):
        return Refused(call_id, "argv is a list of strings")
    stdin = value.get("stdin")
    if stdin is not None and not isinstance(stdin, str):
        return Refused(call_id, "stdin is a string or null")
    stream = value.get("stream", False)
    if not isinstance(stream, bool):
        return Refused(call_id, "stream is true or false")
    return Request(call_id, argv, stdin, stream)


def read_line(source: IO[bytes], limit: int) -> bytes | object | None:
    """The next line without its newline, ``None`` at the end of input, or :data:`TOO_LONG`.

    At most ``limit + 1`` bytes are held at a time; the rest of a line that is too long is read
    in small pieces and dropped, so no input makes the worker hold more than one limit of it.
    """
    chunk = source.readline(limit + 1)
    if not chunk:
        return None
    if chunk.endswith(b"\n"):
        return chunk[:-1]
    if len(chunk) <= limit:
        return chunk  # the last line, without a newline
    while True:
        rest = source.readline(_DISCARD_BYTES)
        if not rest or rest.endswith(b"\n"):
            return TOO_LONG


# -- the calls ------------------------------------------------------------------------------------

#: ``run(request, emit, token, gone)`` runs one command and returns its envelope.
Run = Callable[[Request, Callable[[dict[str, Any]], None] | None, Any, Callable[[], bool]], Any]


@dataclass
class _Call:
    request: Request
    size: int
    token: Any


def _internal(exc: BaseException) -> dict[str, Any]:
    """The envelope of a bug that escaped the runner (also a Rust panic): the call still gets
    its answer."""
    error, _ = runner.error_info(exc)
    if error["code"] == "INTERNAL":
        error["details"] = {**error["details"], "type": type(exc).__name__}
    return runner.error_envelope(error)


def _cancelled() -> dict[str, Any]:
    return _usage("cancelled", "CANCELLED")


def _is_cancelled(envelope: Any) -> bool:
    return (
        isinstance(envelope, dict)
        and not envelope.get("ok", False)
        and envelope.get("error", {}).get("code") == "CANCELLED"
    )


class Calls:
    """The calls of one worker: at most ``max_jobs`` run at once, the others wait in order.

    The waiting calls are bounded: at most :data:`MAX_WAITING` of them, and no more bytes of
    requests than one longest line, so a flood of requests is answered ``TOO_MANY_CALLS`` and
    does not grow the process.
    """

    def __init__(
        self,
        run: Run,
        send: Callable[[dict[str, Any]], bool],
        gone: Callable[[], bool],
        *,
        max_jobs: int,
        waiting_bytes: int,
        make_token: Callable[[], Any],
    ) -> None:
        self._run = run
        self._send = send
        self._gone = gone
        self._max_jobs = max(1, max_jobs)
        self._waiting_cap = waiting_bytes
        self._make_token = make_token
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._calls: dict[str, _Call] = {}  # in flight: waiting and running, by id
        self._waiting: collections.deque[_Call] = collections.deque()
        self._waiting_size = 0
        self._running = 0
        self._unanswered = 0  # accepted calls whose last line is not written yet

    # -- coming in ------------------------------------------------------------------------------

    def refuse(self, call_id: str | None, message: str) -> None:
        """Answer a line the worker cannot run with the ``USAGE`` envelope."""
        self._send({"id": call_id, "envelope": _usage(message)})

    def submit(self, request: Request, size: int) -> None:
        """Start the call at once when a slot is free, else queue it; refuse it when it cannot
        be kept."""
        call = _Call(request, size, self._make_token())
        refusal: dict[str, Any] | None = None
        with self._lock:
            if request.id in self._calls:
                refusal = _usage(f"the id '{request.id}' is already in use by a call")
                answer_id: str | None = None
            elif self._running >= self._max_jobs and self._cannot_wait(size):
                answer_id = request.id
                refusal = _usage(
                    f"the worker already holds {len(self._waiting)} waiting calls; wait for one "
                    "to finish",
                    "TOO_MANY_CALLS",
                    limit=str(MAX_WAITING),
                )
            else:
                self._calls[request.id] = call
                self._unanswered += 1
                self._waiting.append(call)
                self._waiting_size += size
        if refusal is not None:
            self._send({"id": answer_id, "envelope": refusal})
            return
        self._start_waiting()

    def _cannot_wait(self, size: int) -> bool:
        if len(self._waiting) >= MAX_WAITING:
            return True
        return bool(self._waiting) and self._waiting_size + size > self._waiting_cap

    def cancel(self, call_id: str) -> None:
        """Cancel one call, and no other; the id of a call that is gone is ignored."""
        with self._lock:
            call = self._calls.get(call_id)
            if call is None:
                return
            call.token.cancel()
            queued = call in self._waiting
            if queued:
                self._waiting.remove(call)
                self._waiting_size -= call.size
                del self._calls[call_id]
        if queued:
            self._answer(call, _cancelled())
            self._settle(call, running=False)

    def cancel_all(self) -> None:
        with self._lock:
            ids = list(self._calls)
        for call_id in ids:
            self.cancel(call_id)

    # -- running --------------------------------------------------------------------------------

    def _start_waiting(self) -> None:
        with self._lock:
            while self._running < self._max_jobs and self._waiting:
                call = self._waiting.popleft()
                self._waiting_size -= call.size
                self._running += 1
                name = f"vt-worker-{call.request.id[:32]}"
                threading.Thread(target=self._work, args=(call,), name=name, daemon=True).start()

    def _work(self, call: _Call) -> None:
        request = call.request
        try:
            if request.stream:
                command = " ".join(request.argv[:2])
                self._event(request, {"event": "start", "call_id": request.id, "command": command})
            if call.token.cancelled:
                envelope = _cancelled()
            else:
                emit = (lambda event: self._event(request, event)) if request.stream else None
                envelope = self._run(request, emit, call.token, self._gone)
        except BaseException as exc:  # a bug or a Rust panic still answers its call
            envelope = _internal(exc)
        with self._lock:
            self._calls.pop(request.id, None)  # the id is free before the app reads the answer
        try:
            self._answer(call, envelope)
        finally:
            self._settle(call, running=True)

    def _event(self, request: Request, event: dict[str, Any]) -> None:
        self._send({"id": request.id, "event": event})

    def _answer(self, call: _Call, envelope: Any) -> None:
        """The last line of a call: its envelope, or for a stream the ``result`` or ``error``
        event, after a ``cancelled`` event when it was cancelled (as the gateway streams)."""
        request = call.request
        if not request.stream:
            self._send({"id": request.id, "envelope": envelope})
            return
        if _is_cancelled(envelope):
            message = envelope["error"]["message"]
            self._event(request, {"event": "cancelled", "message": message})
        name = "result" if envelope.get("ok") else "error"
        self._event(request, {"event": name, **envelope})

    def _settle(self, call: _Call, *, running: bool) -> None:
        with self._lock:
            if running:
                self._running -= 1
            self._unanswered -= 1
            self._changed.notify_all()
        self._start_waiting()

    # -- going out ------------------------------------------------------------------------------

    def wait_idle(self, timeout: float) -> bool:
        """True once every accepted call has written its last line."""
        with self._changed:
            return self._changed.wait_for(lambda: self._unanswered == 0, timeout)


# -- the process ----------------------------------------------------------------------------------


class Session:
    """One run of the worker over a pair of pipes: read requests, answer, end."""

    def __init__(
        self,
        source: IO[bytes],
        sink: IO[bytes],
        run: Run,
        *,
        max_jobs: int,
        limit: int,
        make_token: Callable[[], Any],
    ) -> None:
        self._source = source
        self._sink = sink
        self._limit = limit
        self._write_lock = threading.Lock()
        self._left = threading.Event()  # the app is gone: end of input or a closed output
        self._broken = threading.Event()  # nobody reads the output any more
        self._signalled = threading.Event()
        self._stop = threading.Event()
        self.calls = Calls(
            run,
            self._send,
            self._left.is_set,
            max_jobs=max_jobs,
            waiting_bytes=limit,
            make_token=make_token,
        )

    def _send(self, payload: dict[str, Any]) -> bool:
        data = (runner.dumps(payload) + "\n").encode("utf-8", "replace")
        with self._write_lock:
            if self._broken.is_set():
                return False
            try:
                self._sink.write(data)
                self._sink.flush()
            except (OSError, ValueError):
                self._broken.set()
        if self._broken.is_set():
            self._stop.set()
            return False
        return True

    def interrupt(self) -> None:
        """A signal came (called from its handler): cancel every call, answer and exit 4."""
        self._signalled.set()
        self._stop.set()

    def _read(self) -> None:
        try:
            while not self._broken.is_set():
                line = read_line(self._source, self._limit)
                if line is None:
                    return
                self._handle(line)
        finally:
            self._left.set()
            self._stop.set()

    def _handle(self, line: object) -> None:
        if line is TOO_LONG:
            self.calls.refuse(None, f"the line is longer than {self._limit} bytes")
            return
        if not isinstance(line, bytes):
            return
        parsed = parse(line)
        if isinstance(parsed, Request):
            self.calls.submit(parsed, len(line))
        elif isinstance(parsed, Cancel):
            self.calls.cancel(parsed.id)
        else:
            self.calls.refuse(parsed.id, parsed.message)

    def serve(self) -> int:
        """Run until the input ends and every call has answered; the exit code."""
        threading.Thread(target=self._read, name="vt-worker-read", daemon=True).start()
        # Python runs a signal handler in the main thread only, and a wait without a limit never
        # wakes up for a signal that the system gave to another thread.
        while not self._stop.wait(_POLL_S):
            pass
        self._left.set()  # a command that sends orders or children sees the app has gone
        cancelled = False
        deadline = 0.0
        while not self.calls.wait_idle(_POLL_S):
            if (self._signalled.is_set() or self._broken.is_set()) and not cancelled:
                self.calls.cancel_all()
                cancelled = True
                deadline = time.monotonic() + CANCEL_GRACE_S
            if cancelled and time.monotonic() > deadline:
                break
        with self._write_lock, contextlib.suppress(OSError):
            self._sink.close()
        return runner.EXIT_CANCELLED if self._signalled.is_set() else runner.EXIT_OK


def _own_stdio() -> tuple[IO[bytes], IO[bytes]]:
    """Take standard input and output for the protocol and give the process ``/dev/null`` and
    standard error in their place.

    The two descriptors this returns are private (not inherited by a child), so a command's
    ``print``, a library's output from native code and every child process find the replaced 0
    and 1: nothing but an answer reaches the app's pipe and no child reads its requests.
    """
    try:
        inbound = os.dup(0)
        outbound = os.dup(1)
    except OSError as exc:
        raise ConfigError(
            "the worker needs the pipes of the app on standard input and output"
        ) from exc
    null = os.open(os.devnull, os.O_RDWR)
    try:
        os.dup2(null, 0)
        try:
            os.dup2(2, 1)
        except OSError:  # no standard error: output is dropped, never an answer
            os.dup2(null, 1)
    finally:
        os.close(null)
    return os.fdopen(inbound, "rb"), os.fdopen(outbound, "wb")


def _run_in_process(root: Any, shared: runner.Shared) -> Run:
    def run(
        request: Request,
        emit: Callable[[dict[str, Any]], None] | None,
        token: Any,
        gone: Callable[[], bool],
    ) -> Any:
        # A call that sends no stdin reads an empty one: nothing waits on the app's pipe.
        stdin = "" if request.stdin is None else request.stdin
        return runner.run_in_process(
            root, request.argv, shared=shared, emit=emit, cancel=token, stdin=stdin, gone=gone
        )

    return run


def _handle_signals(session: Session) -> Callable[[], None]:
    """Make a signal cancel the calls and end the worker; returns the function that undoes it."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    names = ("SIGINT", "SIGTERM", "SIGHUP")
    numbers = [getattr(signal, name) for name in names if hasattr(signal, name)]
    before = {number: signal.getsignal(number) for number in numbers}

    def on_signal(_number: int, _frame: object) -> None:
        session.interrupt()

    for number in numbers:
        signal.signal(number, on_signal)

    def restore() -> None:
        for number, handler in before.items():
            signal.signal(number, handler)

    return restore


def add(app: typer.Typer) -> None:
    @cmd(app, "worker", "vt.worker.v1", gateway=False)
    def worker(
        env: Env,
        stdio: Annotated[
            bool,
            typer.Option(
                "--stdio", help="Read requests as lines of JSON on stdin, answer on stdout."
            ),
        ] = False,
    ) -> Result:
        """Run the desktop app's long-lived worker over standard input and output."""
        if not stdio:
            raise ConfigError(
                "the worker is reached through standard input and output: pass --stdio"
            )
        from vector_trading import _core
        from vector_trading.cli.main import root_command
        from vector_trading.services.store_recover import interrupt_dead_runs

        settings = env.settings
        shared = runner.Shared(settings, env.store, None, extra={"origin": "local"})
        interrupt_dead_runs(settings.db_path)  # Spec 12 section 5.1: runs whose process died
        root = root_command()
        source, sink = _own_stdio()
        session = Session(
            source,
            sink,
            _run_in_process(root, shared),
            max_jobs=settings.max_jobs,
            limit=line_limit(settings.max_upload_mb),
            make_token=_core.CancelToken,
        )
        restore = _handle_signals(session)
        typer.echo(
            f"vth worker: pid {os.getpid()}, up to {settings.max_jobs} calls at once", err=True
        )
        try:
            code = session.serve()
        finally:
            restore()
        typer.echo(f"vth worker: stopped (exit {code})", err=True)
        sys.stderr.flush()
        raise typer.Exit(code)
