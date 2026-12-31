"""Where a job of a form may run, asked before it is started (``jobs places``, Spec 28 section 3.3).

What the job needs comes from ``rules.job_spec`` and whether a worker fits from
``readiness.verdict``: the two functions ``--on`` uses, so the form and the start never disagree.
Nothing is started, sent or stored here; a worker is asked for ``nodes ready`` and nothing else.

A paired laptop reads the answer too. It names a worker, its state and what of *this* job it lacks:
never an address, a certificate, a path or anything else the worker has.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.dispatch import readiness, rules
from vector_trading.services.remote import node_watch, nodes

#: The word of a form and the command it starts.
FORMS: Mapping[str, str] = {
    "setup": "alphas setup",
    "optimize": "optimize",
    "download": "data download",
}
#: Workers asked at once: one that is silent holds up nobody else's answer.
ASKED_AT_ONCE = 8
#: Why a worker was not checked. The text of a failed call names the worker's address.
SILENT = "the worker gave no answer the main could check"


def _given(kind: str, alpha: str | None, dataset: str | None, legs: list[str]) -> dict[str, Any]:
    """The parameters of the start command, as its form sends them."""
    if kind == "alphas setup":
        return {"name": alpha, "dataset": dataset, "run": True}
    if kind == "optimize":
        return {"alpha": alpha, "dataset": dataset}
    named = json.dumps([{"source": source} for source in legs]) if legs else None
    return {"dataset_id": dataset, "legs": named}


def _load(report: Mapping[str, Any]) -> dict[str, int | None] | None:
    spool, capacity = report.get("spool"), report.get("capacity")
    running = spool.get("running") if isinstance(spool, dict) else None
    if not isinstance(running, int):
        return None
    return {"running": running, "capacity": capacity if isinstance(capacity, int) else None}


def _row(
    spec: dict[str, Any],
    node: Mapping[str, Any],
    state: str,
    reason: str | None,
    report: dict[str, Any] | None,
) -> dict[str, Any]:
    checked = state == "connected" and report is not None
    found = readiness.verdict(spec, report) if checked else None
    return {
        "id": node["id"],
        "name": node["name"],
        "state": state,
        "reason": SILENT if state == "unverifiable" else reason,
        "checked": checked,
        "ok": found["ok"] if found else None,
        "send": [item["id"] for item in found["send"]] if found else [],
        "reasons": found["reasons"] if found else [],
        "missing_dataset": found["missing_dataset"] if found else None,
        "missing_plugin": found["missing_plugin"] if found else None,
        "load": _load(report) if checked and report is not None else None,
    }


def places(
    settings: Any,
    form: str,
    alpha: str | None = None,
    dataset: str | None = None,
    ask: node_watch.Ask = node_watch.ask,
) -> dict[str, Any]:
    """What the job of ``form`` needs and which paired worker has it (``vt.jobs.places.v1``).

    A job that cannot travel raises the refusal of ``rules.job_spec``, as its start does. A
    download that may need a login asks no worker: it stays on the main."""
    kind = FORMS.get(form)
    if kind is None:
        raise ConfigError(f"KIND is one of {', '.join(FORMS)}, not '{form}'")
    home = settings.home
    main = {"id": nodes.identity(home).node_id, "name": nodes.node_name()}
    legs: list[str] = []
    if kind == "data download":
        if alpha is not None:
            raise ConfigError("a download has no alpha: leave out --alpha")
        if dataset is None:
            raise ConfigError("name the dataset the download writes with --dataset")
        if rules.download_needs_login(settings, dataset):
            needs = {"kind": kind, "datasets": [], "plugins": [], "needs_login": True}
            return {"main": main, "needs": needs, "workers": []}
        legs = rules.recorded_sources(settings, dataset)
    spec = rules.job_spec(
        settings, kind, rules.build_argv(kind, _given(kind, alpha, dataset, legs))
    )
    active = [node for node in nodes.node_store(home).list_nodes() if not node["revoked"]]
    with ThreadPoolExecutor(ASKED_AT_ONCE, thread_name_prefix="vt-places") as pool:
        asked = list(pool.map(lambda node: ask(home, node), active))
    return {
        "main": main,
        "needs": {
            "kind": kind,
            "datasets": [
                {key: item[key] for key in ("id", "fingerprint", "size_bytes")}
                for item in spec["datasets"]
            ],
            "plugins": [{"name": p["name"], "version": p["version"]} for p in spec["plugins"]],
            "needs_login": False,
        },
        # A worker that answers that it revoked this main takes no job of it.
        "workers": [
            _row(spec, node, *answer)
            for node, answer in zip(active, asked, strict=True)
            if answer[0] != "revoked"
        ],
    }


__all__ = ["FORMS", "places"]
