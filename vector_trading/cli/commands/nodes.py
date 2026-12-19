"""``nodes`` commands: pair compute workers with the main (Spec 28 section 3.2).

``pair-code`` and ``ready`` run at a worker's own console; ``add``, ``list``, ``status``,
``rename``, ``revoke`` and ``ready NODE`` run at the main; ``self`` at either. None of them is
open to a paired phone or laptop.
"""

import os
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

for _name, _code in (
    ("NameTaken", "NAME_TAKEN"),
    ("PairCodeWrong", "PAIR_CODE_WRONG"),
    ("PairCodeUsed", "PAIR_CODE_USED"),
    ("PairCodeExpired", "PAIR_CODE_EXPIRED"),
    ("PairRateLimited", "PAIR_RATE_LIMITED"),
    ("NodeIdClash", "NODE_ID_CLASH"),
    ("AlreadyPaired", "ALREADY_PAIRED"),
):
    runner.ERROR_CODES[_name] = (_code, runner.EXIT_USER)

nodes_app = typer.Typer(
    help="Distributed mode: pair compute workers with this main.", no_args_is_help=True
)

__all__ = ["add"]


def _node(env: Env, node_id: str) -> dict[str, Any]:
    from vector_trading.services.remote.nodes import node_store

    found = node_store(env.settings.home).get(node_id)
    if found is None:
        raise ConfigError(f"node '{node_id}' not found; list them with: vth nodes list")
    return found


def _public(node: dict[str, Any]) -> dict[str, Any]:
    from vector_trading.services.remote.nodes import view

    return view(node)


def ready_report(env: Env) -> dict[str, Any]:
    """This home as a worker: identity, protocol, whether it holds any venue credential, and
    its datasets (with fingerprints), plugin versions and the jobs it runs (DIST-05)."""
    from vector_trading.services.dispatch import readiness
    from vector_trading.services.remote import nodes
    from vector_trading.version import __version__

    me = nodes.identity(env.settings.home)
    credentials = nodes.holds_credentials(env.settings.home, dict(os.environ))
    reasons = ["this home holds venue credentials; a worker keeps none"] if credentials else []
    return {
        "node_id": me.node_id,
        "name": nodes.node_name(),
        "version": __version__,
        "protocol": nodes.PROTOCOL,
        "protocol_range": [nodes.MIN_PROTOCOL, nodes.MAX_PROTOCOL],
        "os": nodes.os_name(),
        "capacity": nodes.CAPACITY,
        "holds_credentials": credentials,
        "ready": not credentials,
        "reasons": reasons,
        **readiness.report(env.settings),
    }


def check_node(env: Env, node: dict[str, Any]) -> dict[str, Any]:
    """Ask a worker for its ready report and record what came back."""
    from vector_trading.services.remote import node_watch

    state, reason, report = node_watch.ask(env.settings.home, node)
    checked = node_watch.record(env.settings.home, node["id"], state, reason, report) or node
    return {**_public(checked), "report": report if state == "connected" else None}


def _rows(items: list[dict[str, Any]]) -> str:
    rows = [
        {
            "id": n["id"],
            "name": n["name"],
            "url": n["url"],
            "state": n["state"],
            "version": n["version"],
            "os": n.get("os") or "-",
            "verified": n["verified"] or "-",
            "reason": n.get("reason") or "-",
        }
        for n in items
    ]
    return render.table(
        rows,
        [
            ("id", "Node", "l"),
            ("name", "Name", "l"),
            ("url", "Address", "l"),
            ("state", "State", "l"),
            ("version", "Version", "l"),
            ("os", "OS", "l"),
            ("verified", "Last verified", "l"),
            ("reason", "Reason", "l"),
        ],
    )


def add(app: typer.Typer) -> None:
    app.add_typer(nodes_app, name="nodes")

    @cmd(nodes_app, "pair-code", "vt.nodes.pair_code.v1", group="nodes")
    def pair_code_cmd(
        env: Env,
        ttl: Annotated[int, typer.Option(help="TTL in seconds (60..900).")] = 300,
    ) -> Result:
        """At a worker: make the one-time code a main pairs with (needs vth serve --remote)."""
        from vector_trading.services.remote import nodes, pairing, remote_dir
        from vector_trading.services.remote.node_client import Target
        from vector_trading.services.remote.server_json import is_server_live, read_server_json
        from vector_trading.services.remote.store import RemoteStore, check_code_ttl

        check_code_ttl(ttl)
        home = env.settings.home
        info = read_server_json(home)
        if info is None or not is_server_live(info, home=home):
            raise ConfigError(
                "no remote server is running for this home; start one with: "
                "vth serve --remote --tls"
            )
        scheme = str(info.get("scheme", "http"))
        fp = info.get("fp") if scheme == "https" else None
        url = Target(scheme, str(info["host"]), int(info["port"])).url
        me = nodes.identity(home)
        code = RemoteStore(remote_dir(home) / "remote.sqlite3").create_code(
            ttl_seconds=ttl, label="main", scope="worker"
        )
        shown = pairing.format_code(code.code)
        typed = f"vth nodes add {url} --code {shown}" + (f" --fp {fp}" if fp else "")
        data = {
            "code": shown,
            "url": url,
            "fingerprint": fp,
            "node_id": me.node_id,
            "expires": code.expires,
            "ttl_seconds": ttl,
            "command": typed,
        }
        text = render.join(
            render.record(
                [
                    ("Node", me.node_id),
                    ("Address", url),
                    ("Fingerprint", fp or "-"),
                    ("Code", shown),
                    ("Expires", f"{code.expires} (in {ttl // 60} min)"),
                ]
            ),
            f"On the main, run:\n  {typed}",
        )
        if scheme != "https":
            text = render.join(
                render.warning("plain http: a main on another machine refuses it; use --tls"), text
            )
        return Result("vt.nodes.pair_code.v1", data, text)

    @cmd(nodes_app, "add", "vt.nodes.add.v1", group="nodes")
    def add_cmd(
        env: Env,
        url: Annotated[str, typer.Argument(help="The worker's address, https://HOST:PORT.")],
        code: Annotated[str, typer.Option(help="The code the worker's console shows.")],
        fp: Annotated[
            str | None, typer.Option("--fp", help="The worker's certificate fingerprint.")
        ] = None,
        name: Annotated[
            str | None,
            typer.Option(help="What to call the worker (else its host name); unique."),
        ] = None,
        check: Annotated[
            bool,
            typer.Option(
                "--check",
                help="Only ask the worker who it is and how long the code lasts; keep nothing.",
            ),
        ] = False,
    ) -> Result:
        """At the main: pair with a worker and keep it, its pinned fingerprint and its token."""
        from vector_trading.services.remote import node_client

        if check:
            seen = node_client.probe(env.settings.home, url, code, fp)
            text = render.record(
                [
                    ("Node", seen["node_id"]),
                    ("Host", seen["hostname"]),
                    ("Address", seen["url"]),
                    ("Version", seen["version"]),
                    ("OS", seen["os"] or "-"),
                    ("Fingerprint", seen["fingerprint"] or "-"),
                    ("Code", f"{seen['code_seconds_left']} s left"),
                ]
            )
            return Result("vt.nodes.add.v1", seen, render.join(text, "Nothing was stored."))
        node = node_client.add(env.settings.home, url, code, fp, name)
        text = f"Added worker {node['id']} ({node['name']}) at {node['url']}."
        return Result("vt.nodes.add.v1", _public(node), text)

    @cmd(nodes_app, "list", "vt.nodes.list.v1", group="nodes")
    def list_cmd(env: Env) -> Result:
        """At the main: the workers it added, newest first, with their last known state."""
        from vector_trading.services.remote.nodes import identity, node_store

        items = [_public(n) for n in node_store(env.settings.home).list_nodes()]
        me = identity(env.settings.home).node_id
        text = _rows(items) if items else "No workers. Add one with: vth nodes add URL --code CODE"
        return Result("vt.nodes.list.v1", {"node_id": me, "items": items}, text)

    @cmd(nodes_app, "status", "vt.nodes.status.v1", group="nodes")
    def status_cmd(
        env: Env,
        node_id: Annotated[str | None, typer.Argument(help="One worker; all when omitted.")] = None,
    ) -> Result:
        """At the main: ask each worker now; one that does not answer is unverifiable."""
        from vector_trading.services.remote.nodes import node_store

        if node_id is not None:
            targets = [_node(env, node_id)]
        else:
            targets = [n for n in node_store(env.settings.home).list_nodes() if not n["revoked"]]
        items = [_public(n) if n["revoked"] else check_node(env, n) for n in targets]
        text = _rows(items) if items else "No workers."
        return Result("vt.nodes.status.v1", {"items": items}, text)

    @cmd(nodes_app, "rename", "vt.nodes.rename.v1", group="nodes")
    def rename_cmd(
        env: Env,
        node_id: Annotated[str, typer.Argument(help="The worker's node id.")],
        name: Annotated[str, typer.Option(help="The new name: 1 to 64 characters, unique.")],
    ) -> Result:
        """At the main: give a worker a name no other active worker has."""
        from vector_trading.services.remote.nodes import node_store

        was = _node(env, node_id)["name"]
        node = _public(node_store(env.settings.home).rename(node_id, name))
        return Result("vt.nodes.rename.v1", node, f"Renamed {node_id}: {was} -> {node['name']}.")

    @cmd(nodes_app, "self", "vt.nodes.self.v1", group="nodes")
    def self_cmd(env: Env) -> Result:
        """This home as a node: its role, node id, name, version, protocol range and workers."""
        from vector_trading.services.remote import nodes, remote_dir
        from vector_trading.services.remote.store import RemoteStore
        from vector_trading.version import __version__

        home = env.settings.home
        me = nodes.identity(home)
        workers = [n for n in nodes.node_store(home).list_nodes() if not n["revoked"]]
        store = RemoteStore(remote_dir(home) / "remote.sqlite3")
        mains = [d for d in store.devices() if d.scope == "worker" and not d.revoked]
        role = "worker" if mains and not workers else "main"
        data = {
            "role": role,
            "node_id": me.node_id,
            "name": nodes.node_name(),
            "version": __version__,
            "protocol": nodes.PROTOCOL,
            "protocol_range": {"min": nodes.MIN_PROTOCOL, "max": nodes.MAX_PROTOCOL},
            "os": nodes.os_name(),
            "capacity": nodes.CAPACITY,
            "workers": len(workers),
            "mains": len(mains),
        }
        text = render.record(
            [
                ("Role", role),
                ("Node", me.node_id),
                ("Name", data["name"]),
                ("Version", __version__),
                ("Protocol", f"{nodes.MIN_PROTOCOL} to {nodes.MAX_PROTOCOL}"),
                ("OS", data["os"]),
                ("Workers", str(len(workers))),
                ("Paired mains", str(len(mains))),
            ]
        )
        return Result("vt.nodes.self.v1", data, text)

    @cmd(nodes_app, "reset-id", "vt.nodes.reset_id.v1", group="nodes", gateway=False)
    def reset_id_cmd(env: Env) -> Result:
        """At a worker's own console: a new node id for a copied home; refused while paired."""
        from vector_trading.services.remote import nodes, remote_dir
        from vector_trading.services.remote.store import RemoteStore

        home = env.settings.home
        mains = [
            d
            for d in RemoteStore(remote_dir(home) / "remote.sqlite3").devices()
            if d.scope == "worker" and not d.revoked
        ]
        if mains:
            raise ConfigError(
                "a main is paired with this home: revoke it first (at the main: vth nodes revoke "
                f"ID; or here: vth remote revoke {mains[0].id}), then reset the id"
            )
        if any(not n["revoked"] for n in nodes.node_store(home).list_nodes()):
            raise ConfigError("this home is a main with workers: it keeps its node id")
        old = nodes.identity(home).node_id
        (remote_dir(home) / nodes.KEY_FILE).unlink(missing_ok=True)
        new = nodes.identity(home).node_id
        data = {"node_id": new, "was": old}
        return Result("vt.nodes.reset_id.v1", data, f"New node id {new} (was {old}).")

    @cmd(nodes_app, "revoke", "vt.nodes.revoke.v1", group="nodes")
    def revoke_cmd(
        env: Env, node_id: Annotated[str, typer.Argument(help="The worker's node id.")]
    ) -> Result:
        """At the main: unpair at the worker when it answers, and forget its token."""
        from vector_trading.services.remote import node_client

        node = _node(env, node_id)
        if node["revoked"]:
            data = {"node_id": node_id, "revoked": False, "worker_confirmed": None}
            return Result("vt.nodes.revoke.v1", data, f"{node_id} was already revoked.")
        confirmed = node_client.revoke(env.settings.home, node)
        cancelled = _cancel_placed(env, node_id)
        data = {
            "node_id": node_id,
            "revoked": True,
            "worker_confirmed": confirmed,
            "jobs_cancelled": cancelled,
        }
        tail = "" if confirmed else " The worker did not confirm: its state is unverifiable."
        return Result("vt.nodes.revoke.v1", data, f"Revoked {node_id}.{tail}")

    @cmd(nodes_app, "ready", "vt.nodes.ready.v1", group="nodes")
    def ready_cmd(
        env: Env,
        node_id: Annotated[
            str | None, typer.Argument(help="Ask this worker; else this home.")
        ] = None,
    ) -> Result:
        """This home's ready report, or a worker's when NODE is given (at the main)."""
        if node_id is None:
            data = ready_report(env)
        else:
            checked = check_node(env, _node(env, node_id))
            report = checked["report"] or {}
            reasons = list(report.get("reasons") or [])
            if checked["state"] != "connected":
                reasons.insert(0, checked.get("reason") or checked["state"])
            data = {**report, "node_id": node_id, "state": checked["state"]}
            data["ready"] = checked["state"] == "connected" and bool(report.get("ready"))
            data["reasons"] = reasons
        verdict = "ready" if data["ready"] else "not ready: " + "; ".join(data["reasons"])
        return Result("vt.nodes.ready.v1", data, f"{data['node_id']}: {verdict}")


def _cancel_placed(env: Env, node_id: str) -> int:
    """Cancel the jobs placed on a revoked worker that have not started there."""
    from vector_trading.services.job_registry import JobRegistry

    return JobRegistry(env.settings.data_dir).cancel_placed(node_id)
