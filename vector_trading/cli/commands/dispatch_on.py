"""``--on WORKER`` of ``backtest``, ``optimize``, ``data download`` and ``alphas setup --run``
(Spec 28 section 3.3).

The command is placed (``services/dispatch/placement``), its job is kept in the main's registry
with the reason, and it runs on the chosen worker or, for ``--on auto`` with no ready worker or
``--on main``, here. The result is the command's own envelope data with a ``dispatch`` block.
The ``cell`` events of a setup's matrix are forwarded as the worker reports them (UX11-27): each
change of a cell once, then ``finished``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result

On = Annotated[
    str | None,
    typer.Option(
        "--on",
        help="Run on a paired worker: its node id or name; auto (the only ready worker, else "
        "this main) or main.",
    ),
]


class DispatchError(Exception):
    """A dispatched job's own error, with its code (``runner._DECLARING``)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = 4 if code == "CANCELLED" else 1
        self.details = details or {}


def _registry(env: Env) -> Any:
    from vector_trading.services.job_registry import JobRegistry

    shared = env.shared
    found = shared.extra.get("job_registry") if shared is not None else None
    return found if found is not None else JobRegistry(env.settings.data_dir)


def _raise_for(envelope: dict[str, Any], job_id: str, where: str) -> None:
    error = envelope.get("error") or {}
    code = str(error.get("code") or "ERROR")
    message = str(error.get("message") or "the job failed")
    raise DispatchError(code, f"{message} (job {job_id} {where})", {"job_id": job_id})


#: The events of a dispatched command that are forwarded as they are: a setup's matrix.
FORWARDED = frozenset({"cell", "finished"})


def _text(kind: str, data: dict[str, Any], body: Callable[[dict[str, Any]], str] | None) -> str:
    from vector_trading.cli.commands.backtests import metrics_table

    where = data["dispatch"]
    if body is not None:
        parts = [body(data)]
    else:
        scalars = [
            (k, v) for k, v in data.items() if not isinstance(v, dict | list) and k != "dispatch"
        ]
        parts = [render.record(scalars)]
        if isinstance(data.get("metrics"), dict) and kind != "data download":
            parts.append("Metrics\n" + metrics_table(data["metrics"]))
    parts.append(f"ran on {where['where']} ({where['placement']}), job {where['job_id']}")
    return render.join(*parts)


class _Cells:
    """Forwards the cells of a setup's matrix the worker keeps in its view of the job: each
    change once. The worker's view is read again only when its progress moved."""

    def __init__(self, env: Env, node: dict[str, Any], job_id: str) -> None:
        self.env = env
        self.node = node
        self.job_id = job_id
        self.seq = 0
        self.percent: float | None = None
        self.last: dict[str, Any] = {}

    def progress(self, stage: str, percent: float, label: str) -> None:
        from vector_trading.errors import ConfigError
        from vector_trading.services.dispatch import client

        self.env.progress(stage, percent, label)
        if percent == self.percent:
            return
        self.percent = percent
        try:
            view = client.status(self.env.settings.home, self.node, self.job_id)
        except ConfigError:  # the follow loop's own call tells what the link does
            return
        self.forward(view)

    def forward(self, view: dict[str, Any]) -> None:
        seq = view.get("cell_seq")
        if not isinstance(seq, int) or seq == self.seq:
            return
        self.seq = seq
        for item in view.get("cells") or []:
            key = item.get("key") if isinstance(item, dict) else None
            cell = item.get("cell") if isinstance(item, dict) else None
            if isinstance(key, str) and isinstance(cell, dict) and self.last.get(key) != cell:
                self.last[key] = cell
                self.env.event("cell", key=key, cell=cell)


def _on_main(env: Env, registry: Any, job_id: str, kind: str, argv: list[str]) -> dict[str, Any]:
    """Run the command here, inside this call, and keep its job row."""
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    def forward(event: dict[str, Any]) -> None:
        if event.get("event") == "progress":
            env.progress(str(event.get("stage")), float(event.get("percent") or 0), "")
        elif event.get("event") == "notice":
            env.notice(str(event.get("message")))
        elif event.get("event") in FORWARDED:
            fields = {k: v for k, v in event.items() if k != "event"}
            env.event(str(event["event"]), **fields)

    registry.start(job_id, env.cancel)
    shared = runner.Shared(env.settings, env.store, getattr(env.shared, "http_factory", None))
    envelope = runner.run_in_process(
        root_command(), argv, shared=shared, emit=forward, cancel=env.cancel, actor=env.call.actor
    )
    registry.finish(job_id, envelope)
    if not envelope.get("ok"):
        _raise_for(envelope, job_id, "on the main")
    data: dict[str, Any] = envelope["data"]
    return data


def run_on(
    env: Env,
    kind: str,
    on: str,
    given: dict[str, Any],
    text: Callable[[dict[str, Any]], str] | None = None,
) -> Result:
    """Place ``kind`` with the parsed parameters ``given`` and run it there; ``text`` writes the
    command's own text of its data (the dispatch line follows it)."""
    from vector_trading.cli.commands.nodes import check_node
    from vector_trading.services.dispatch import dispatcher, placement, readiness, retry, rules
    from vector_trading.services.remote.nodes import node_store

    settings = env.settings
    home = settings.home
    argv = rules.build_argv(kind, given)
    spec = rules.job_spec(settings, kind, argv)

    def check(node: dict[str, Any]) -> placement.Candidate:
        checked = check_node(env, node)
        connected = checked["state"] == "connected"
        verdict = readiness.verdict(spec, checked.get("report")) if connected else None
        return placement.Candidate(node, checked["state"], checked.get("reason"), verdict)

    chosen = placement.place(kind, on, node_store(home).list_nodes(), check)
    expected = dispatcher.expected_fingerprint(settings, kind, argv)
    registry = _registry(env)
    job_id = retry.opened_job()
    if job_id is None:
        job_id, _ = registry.open(
            command=kind, argv=argv, stdin=None, kind="stream", caller=env.actor
        )
    node = chosen.node
    schema = rules.DISPATCHABLE[kind]
    facts = dispatcher.facts_of(registry)
    if node is not None:
        # Before the placement and until the job's row has ended or its result is left waiting:
        # recovery settles a placed job that nobody follows.
        facts.follow(job_id, os.getpid())
    try:
        registry.place(job_id, None if node is None else node["id"], chosen.reason)
        env.notice(f"placement: {chosen.reason} (job {job_id})")
        if node is None:
            data = _on_main(env, registry, job_id, kind, argv)
            where = "main"
        else:
            facts.expect(job_id, expected)
            data = _on_worker(env, registry, job_id, node, spec, chosen.send, expected)
            where = f"{node['name']} ({node['id']})"
        dispatch = {
            "job_id": job_id,
            "where": where,
            "worker_id": None if node is None else node["id"],
            "placement": chosen.reason,
            "imported": data.pop("_imported", None),
        }
        data = {**data, "dispatch": dispatch}
        if node is not None:
            registry.finish(job_id, {"ok": True, "schema": schema, "data": data})
    finally:
        if node is not None:
            facts.unfollow(job_id)
    return Result(schema, data, lambda: _text(kind, data, text))


def _on_worker(
    env: Env,
    registry: Any,
    job_id: str,
    node: dict[str, Any],
    spec: dict[str, Any],
    send: list[dict[str, Any]],
    expected: str | None,
) -> dict[str, Any]:
    from vector_trading import _core
    from vector_trading.services.dispatch import dispatcher, readiness

    settings = env.settings
    home = settings.home
    cells = _Cells(env, node, job_id) if spec["kind"] == "alphas setup" else None
    hooks = dispatcher.Hooks(
        cancel=env.cancel,
        notice=env.notice,
        progress=(
            cells.progress
            if cells is not None
            else lambda stage, percent, label: env.progress(stage, percent, label)
        ),
        poll=dispatcher.POLL_SECONDS,
        lost_after=dispatcher.LOST_SECONDS,
    )
    try:
        for item in send:
            env.notice(f"sending dataset {item['id']} to {node['name']}")
            readiness.send_dataset(
                home,
                node,
                settings,
                item,
                lambda have, total: env.progress("dataset", 0.0, f"{have >> 20}/{total >> 20} MiB"),
            )
        dispatcher.submit(home, node, registry, job_id, spec, hooks)
        facts = dispatcher.facts_of(registry)  # ``run_on`` keeps the follower past this loop
        view = dispatcher._follow(home, node, registry, job_id, hooks, facts)
        if cells is not None:
            cells.forward(view)
        envelope = view.get("envelope") or {}
        if view.get("state") == "lost":
            error = view.get("error") or {}
            registry.settle(job_id, "lost", "LOST", str(error.get("message") or "lost"))
            _raise_for({"error": {"code": "LOST", **error}}, job_id, f"on {node['name']}")
        if view.get("state") != "succeeded" or not envelope.get("ok"):
            error = envelope.get("error") or view.get("error") or {}
            registry.finish(job_id, {"ok": False, "error": error})
            if error.get("code") == "CANCELLED":
                raise _core.CancelledError("cancelled")
            _raise_for({"error": error}, job_id, f"on {node['name']}")
        try:
            imported = dispatcher.take_result(
                home, settings, env.store, node, job_id, spec, view, expected, hooks
            )
        except dispatcher.ResultWaiting as exc:  # the job stays open: recovery imports it
            raise DispatchError("RESULT_WAITING", str(exc), {"job_id": job_id}) from None
        except dispatcher.ImportFailed as exc:
            registry.settle(job_id, "failed", "IMPORT_FAILED", str(exc))
            raise DispatchError("IMPORT_FAILED", str(exc), {"job_id": job_id}) from None
    except (DispatchError, dispatcher.JobLost, _core.CancelledError):
        raise
    except Exception as exc:
        code = str(getattr(exc, "kind", "") or type(exc).__name__)
        registry.settle(job_id, "failed", code, str(exc))
        raise
    if cells is not None:
        env.event("finished")
    data: dict[str, Any] = dict(envelope.get("data") or {})
    data["_imported"] = imported
    return data


__all__ = ["DispatchError", "On", "run_on"]
