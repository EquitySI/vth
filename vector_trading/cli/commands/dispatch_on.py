"""``--on WORKER`` of ``backtest``, ``optimize`` and ``data download`` (Spec 28 section 3.3).

The command is placed (``services/dispatch/placement``), its job is kept in the main's registry
with the reason, and it runs on the chosen worker or, for ``--on auto`` with no ready worker or
``--on main``, here. The result is the command's own envelope data with a ``dispatch`` block.
"""

from __future__ import annotations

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


def _text(kind: str, data: dict[str, Any]) -> str:
    from vector_trading.cli.commands.backtests import metrics_table

    scalars = [
        (k, v) for k, v in data.items() if not isinstance(v, dict | list) and k != "dispatch"
    ]
    where = data["dispatch"]
    parts = [render.record(scalars)]
    if isinstance(data.get("metrics"), dict) and kind != "data download":
        parts.append("Metrics\n" + metrics_table(data["metrics"]))
    parts.append(f"ran on {where['where']} ({where['placement']}), job {where['job_id']}")
    return render.join(*parts)


def _on_main(env: Env, registry: Any, job_id: str, kind: str, argv: list[str]) -> dict[str, Any]:
    """Run the command here, inside this call, and keep its job row."""
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    def forward(event: dict[str, Any]) -> None:
        if event.get("event") == "progress":
            env.progress(str(event.get("stage")), float(event.get("percent") or 0), "")
        elif event.get("event") == "notice":
            env.notice(str(event.get("message")))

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


def run_on(env: Env, kind: str, on: str, given: dict[str, Any]) -> Result:
    """Place ``kind`` with the parsed parameters ``given`` and run it there."""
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
    registry.place(job_id, None if node is None else node["id"], chosen.reason)
    env.notice(f"placement: {chosen.reason} (job {job_id})")
    schema = rules.DISPATCHABLE[kind]
    if node is None:
        data = _on_main(env, registry, job_id, kind, argv)
        where = "main"
    else:
        dispatcher.facts_of(registry).expect(job_id, expected)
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
    return Result(schema, data, lambda: _text(kind, data))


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
    hooks = dispatcher.Hooks(
        cancel=env.cancel,
        notice=env.notice,
        progress=lambda stage, percent, label: env.progress(stage, percent, label),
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
        view = dispatcher.follow(home, node, registry, job_id, hooks)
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
    data: dict[str, Any] = dict(envelope.get("data") or {})
    data["_imported"] = imported
    return data


__all__ = ["DispatchError", "On", "run_on"]
