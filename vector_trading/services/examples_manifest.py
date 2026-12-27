"""The example fund's manifest ``vt.examples.manifest.v1`` (Spec 18 section 8.6).

``vector_trading/examples/manifest.json`` lists what ``vth examples setup`` makes: the demo alphas
and their data and runs, the book ``demo_book``, five departments with twelve agents, three paused
schedules, three demo accounts and the guide. This module reads and checks it, gives its items in
step order, and says which credentials of a demo account are set. It never returns a credential:
a field shows its name, whether it is set and the constant mask.

Nothing here can trade. An account is ``fake`` or a connector of the demo allowlist
(``connectors.demo_guard``), and :func:`check_args` refuses every command that is not one of the
setup's own.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Mapping, Sequence
from importlib import resources
from typing import TYPE_CHECKING, Any, Final

from vector_trading.connectors.demo_guard import (
    DEMO_ENDPOINTS,
    class_base_url,
    require_demo_endpoint,
)
from vector_trading.connectors.models import SECRET_MASK, Environment
from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector

MANIFEST: Final = "vt.examples.manifest.v1"
STEP_COUNT: Final = 15
#: The setup steps whose items are not named by the manifest's own ``step`` fields.
ALPHA_STEP: Final = 1
DATASET_STEP: Final = 2
STRATEGY_STEP: Final = 6
DEPARTMENT_STEP: Final = 7
SCHEDULE_STEP: Final = 13
ACCOUNT_STEP: Final = 14
GUIDE_STEP: Final = 15

#: The in-memory venue: it makes no network call.
FAKE: Final = "fake"
RUN_COMMANDS: Final = frozenset({"backtest", "compare", "optimize"})
#: Every command a setup or an undo runs, by its first words.
COMMANDS: Final[tuple[tuple[str, ...], ...]] = (
    ("data", "download"),
    ("data", "delete"),
    *((name,) for name in sorted(RUN_COMMANDS)),
    ("alphas", "delete"),
    ("runs", "delete"),
    ("departments", "create"),
    ("departments", "edit"),
    ("departments", "delete"),
    ("bots", "create"),
    ("bots", "delete"),
    ("bots", "schedules", "add"),
    ("bots", "schedules", "delete"),
    ("connectors", "add"),
    ("connectors", "remove"),
)
#: Options no command of the example takes, whatever its value.
FORBIDDEN: Final = frozenset({"--live", "--i-understand-live-risk", "--verify", "--field"})


def check_args(args: Sequence[str]) -> None:
    """Refuse a command the example never runs: an order, a live option, a paper session."""
    args = tuple(args)
    if not any(args[: len(words)] == words for words in COMMANDS):
        raise ConfigError(f"the example runs no '{' '.join(args[:2])}' command.")
    options = {word.partition("=")[0] for word in args if word.startswith("--")}
    if options & FORBIDDEN:
        raise ConfigError(f"the example never passes {', '.join(sorted(options & FORBIDDEN))}.")
    values = [args[at + 1 : at + 2] for at, word in enumerate(args) if word == "--env"]
    if "--env" in options and values != [("sandbox",)]:
        raise ConfigError("the example adds sandbox accounts only.")
    if args[:2] == ("bots", "schedules") and args[2] == "add" and "--paused" not in options:
        raise ConfigError("the example adds paused schedules only.")


def _account_problems(accounts: Sequence[Mapping[str, Any]]) -> list[str]:
    found = []
    for account in accounts:
        key, venue = account["key"], account["venue"]
        allowed = venue == FAKE or venue in DEMO_ENDPOINTS
        kind = "fake" if venue == FAKE else "sandbox"
        if not allowed or account["kind"] != kind or key.partition(":")[0] != venue:
            found.append(f"account {key} is not a demo account")
    return found


def _team_problems(document: Mapping[str, Any]) -> list[str]:
    found = []
    departments = {row["id"]: row for row in document["departments"]}
    agents = {row["id"]: row for row in document["agents"]}
    for agent in agents.values():
        if agent["department"] not in departments:
            found.append(f"agent {agent['id']} is in no department of the manifest")
        if agent["available"] != (agent["template"] is not None):
            found.append(f"agent {agent['id']} has a template only when it is available")
        if agent["available"] == bool(agent["reason"]):
            found.append(f"agent {agent['id']} gives a reason only when it is not available")
    for department in departments.values():
        head = department["head"]
        if head is not None and agents.get(head, {}).get("department") != department["id"]:
            found.append(f"the head of {department['id']} is not one of its agents")
    for schedule in document["schedules"]:
        if schedule["paused"] is not True:
            found.append(f"schedule {schedule['id']} is not paused")
        if not agents.get(schedule["agent"], {}).get("available"):
            found.append(f"schedule {schedule['id']} has no agent")
    return found


def problems(document: Mapping[str, Any]) -> list[str]:
    """What is wrong with a manifest; an empty list for one that can be set up."""
    if document.get("schema") != MANIFEST:
        return [f"the schema is not {MANIFEST}"]
    found = []
    for name in ("steps", "undo_steps"):
        if len(document[name]) != STEP_COUNT:
            found.append(f"{name} must hold {STEP_COUNT} labels")
    for row in (*document["runs"], *document["agents"]):
        if not 1 <= row["step"] <= STEP_COUNT:
            found.append(f"{row['id']} is in no step")
    for run in document["runs"]:
        if "book" in run:
            if run["book"] != document["strategy"]["name"]:
                found.append(f"run {run['id']} reads an unknown book")
        elif run["args"][0] not in RUN_COMMANDS:
            found.append(f"run {run['id']} is no backtest, comparison or optimization")
        elif run["id"].partition("-")[0] != run["args"][0]:
            found.append(f"run {run['id']} is not named after its command")
    for dataset in document["datasets"]:
        if dataset["args"][:2] != ["-s", "synthetic"]:
            found.append(f"dataset {dataset['id']} is not simulated")
    return [*found, *_team_problems(document), *_account_problems(document["accounts"])]


@functools.cache
def load() -> Mapping[str, Any]:
    """The manifest the package ships, checked."""
    text = resources.files("vector_trading.examples").joinpath("manifest.json").read_text("utf-8")
    document: dict[str, Any] = json.loads(text)
    found = problems(document)
    if found:
        raise ConfigError(f"the example manifest is not valid: {'; '.join(found)}.")
    return document


def _item(kind: str, item_id: str, name: str, step: int) -> dict[str, Any]:
    return {
        "kind": kind,
        "id": item_id,
        "name": name,
        "state": "waiting",
        "reason": None,
        "error": None,
        "step": step,
        "owned": False,
        "ref": None,
    }


def items(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every item of the manifest in step order, none of them made yet."""
    guide = manifest["guide"]
    strategy = manifest["strategy"]["name"]
    rows = [_item("alpha", name, name, ALPHA_STEP) for name in manifest["alphas"]]
    rows += [_item("dataset", row["id"], row["id"], DATASET_STEP) for row in manifest["datasets"]]
    rows.append(_item("strategy", strategy, strategy, STRATEGY_STEP))
    rows += [_item("run", row["id"], row["name"], row["step"]) for row in manifest["runs"]]
    rows += [
        _item("department", row["id"], row["name"], DEPARTMENT_STEP)
        for row in manifest["departments"]
    ]
    for row in manifest["agents"]:
        agent = _item("agent", row["id"], row["name"], row["step"])
        if not row["available"]:
            agent.update(state="not_available", reason=row["reason"])
        rows.append(agent)
    rows += [
        _item("schedule", row["id"], row["name"], SCHEDULE_STEP) for row in manifest["schedules"]
    ]
    rows += [_item("account", row["key"], row["key"], ACCOUNT_STEP) for row in manifest["accounts"]]
    rows.append(_item("guide", guide, f"{guide} in your home folder", GUIDE_STEP))
    return sorted(rows, key=lambda row: int(row["step"]))


def waiting_steps(manifest: Mapping[str, Any], kind: str = "setup") -> list[dict[str, Any]]:
    """The fifteen steps of a setup or an undo, none of them started."""
    labels = manifest["steps" if kind == "setup" else "undo_steps"]
    return [
        {"index": index, "label": label, "state": "waiting", "reason": None, "error": None}
        for index, label in enumerate(labels, start=1)
    ]


# -- the demo accounts ----------------------------------------------------------------------------


def sandbox_class(venue: str) -> type[Connector]:
    """The class of a sandbox venue, proved to be core's own at the allowlisted demo host.

    The proof runs whether or not demo-only mode is on, so the example adds no other endpoint.
    """
    from vector_trading.connectors import registry

    cls = registry.resolve(venue, Environment.SANDBOX)
    base_url = class_base_url(cls, Environment.SANDBOX)
    require_demo_endpoint(venue, Environment.SANDBOX, cls, base_url)
    return cls


def missing_plugin(venue: str) -> str | None:
    """The sentence of a connector whose plugin is not installed; ``None`` for one that is here or
    that no plugin of the list serves."""
    from vector_trading.connectors import registry
    from vector_trading.services import plugin_starter

    if venue == FAKE or registry.served_by(venue, registry.discover()):
        return None
    return plugin_starter.sentence("connector", venue)


def account_fields(venue: str, env: Mapping[str, str]) -> list[dict[str, Any]]:
    """The credentials a sandbox venue reads from ``env``: whether each is set, never its value."""
    from vector_trading.connectors.credentials import env_field_overrides

    if venue == FAKE:
        return []
    specs = [spec for spec in sandbox_class(venue).fields if spec.required]
    present = env_field_overrides(env, venue, [spec.name for spec in specs])
    return [
        {"name": spec.name, "label": spec.label, "set": spec.name in present, "value": SECRET_MASK}
        for spec in specs
    ]


def account_command(account: Mapping[str, Any], exists: bool) -> str | None:
    """What the person types at the terminal for an account, where its secrets are asked for."""
    if account["kind"] == "fake":
        return None
    if exists:
        return f"vth connectors auth {account['key']}"
    venue, _, name = account["key"].partition(":")
    return f"vth connectors add {venue} --account {name}"


def listing(manifest: Mapping[str, Any], env: Mapping[str, str], there: set[str]) -> dict[str, Any]:
    """``vth examples list``: the manifest as a client draws it. ``there`` names the accounts this
    home has."""
    from vector_trading.connectors.errors import ConnectorError

    accounts = []
    for account in manifest["accounts"]:
        try:
            fields = account_fields(account["venue"], env)
        except ConnectorError:  # a broken connector package: the setup reports it
            fields = []
        accounts.append(
            {
                **account,
                "fields": fields,
                "command": account_command(account, account["key"] in there),
            }
        )
    return {
        "manifest": MANIFEST,
        "steps": list(manifest["steps"]),
        "undo_steps": list(manifest["undo_steps"]),
        "departments": [
            {key: row[key] for key in ("id", "name", "head")} for row in manifest["departments"]
        ],
        "agents": [
            {
                key: row[key]
                for key in ("id", "name", "department", "template", "available", "reason")
            }
            for row in manifest["agents"]
        ],
        "schedules": [
            {key: row[key] for key in ("id", "name", "agent", "cron", "paused")}
            for row in manifest["schedules"]
        ],
        "strategy": {key: manifest["strategy"][key] for key in ("name", "alphas")},
        "alphas": list(manifest["alphas"]),
        "datasets": [row["id"] for row in manifest["datasets"]],
        "runs": [row["id"] for row in manifest["runs"]],
        "accounts": accounts,
        "guide": manifest["guide"],
    }


__all__ = [
    "COMMANDS",
    "MANIFEST",
    "STEP_COUNT",
    "account_command",
    "account_fields",
    "check_args",
    "items",
    "listing",
    "load",
    "missing_plugin",
    "problems",
    "sandbox_class",
    "waiting_steps",
]
