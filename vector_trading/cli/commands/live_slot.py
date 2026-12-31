"""``live slot ACCOUNT``: what runs on an account, what could, and each gate as numbers.

It only reads: the account's redacted view, its fill journal and the strategy tables. It calls
no venue and builds no order. A change goes through ``strategies assign`` and the stop through
``strategies unassign``, with every gate; no option here skips one.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd


def _gates_text(gates: list[dict[str, Any]]) -> str:
    rows = [
        {
            "gate": g["gate"],
            "ok": "ok" if g["ok"] else "not yet",
            "count": ", ".join(f"{p['done']} of {p['total']} {p['unit']}" for p in g["parts"]),
            "missing": g["missing"] or "",
        }
        for g in gates
    ]
    return render.table(
        rows,
        [("gate", "Gate", "l"), ("ok", "", "l"), ("count", "Count", "l"),
         ("missing", "Missing", "l")],
    )  # fmt: skip


def _mode(run_mode: str, picked: list[str] | None) -> str:
    said = "paper: no order is sent" if run_mode == "paper" else "live"
    return said if picked is None else f"{said}, {', '.join(picked)} only"


def _text(document: dict[str, Any]) -> str:
    slot = document["slot"]
    head = [("account", f"{document['account']} ({document['environment']})")]
    if slot is None:
        head.append(("runs", "nothing"))
    else:
        head += [
            ("runs", f"{slot['source']} {slot['name']} ({slot['strategy']})"),
            ("mode", _mode(slot["run_mode"], slot["picked"])),
            ("since", slot["since"]),
        ]
    if document["pending"] is not None:
        pending = document["pending"]
        to = "nothing" if pending["strategy"] is None else (
            f"{pending['strategy']}@{pending['version']}, "
            f"{_mode(pending['run_mode'], pending['picked'])},"
        )  # fmt: skip
        head.append(("next", f"{to} from {pending['effective_from']}"))
    blocks = [render.record(head)]
    if slot is not None:
        blocks.append("Gates\n" + _gates_text(slot["gates"]))
    for choice in document["choices"]:
        label = choice["assign"] or "no saved version"
        blocks.append(
            f"{choice['source']} {choice['name']} ({label})\n" + _gates_text(choice["gates"])
        )
    blocks.append(
        "Change it with 'vth strategies assign ACCOUNT NAME@V', stop it with "
        "'vth strategies unassign ACCOUNT'; both ask for the gates of the change."
    )
    return render.join(*blocks)


def add(live_app: typer.Typer) -> None:
    @cmd(live_app, "slot", "vt.live.slot.v1", group="live")
    def live_slot(
        env: Env,
        account: Annotated[str, typer.Argument(help="The account, written <connector>:<account>.")],
        choices: Annotated[
            str | None,
            typer.Option(
                "--choices",
                help="Also list the choices of: alpha, strategy or portfolio (none yet).",
            ),
        ] = None,
        query: Annotated[
            str, typer.Option("--query", help="Only choices whose name holds this text.")
        ] = "",
    ) -> Result:
        """The run slot of an account: what runs, the choices and each gate as numbers."""
        from vector_trading.cli.commands.connectors import _run
        from vector_trading.errors import ConfigError
        from vector_trading.services import alphas as alpha_service
        from vector_trading.services import library
        from vector_trading.services.strategies import slot

        if choices is not None and choices not in slot.SOURCES:
            raise ConfigError(f"--choices takes {' or '.join(slot.SOURCES)}.")

        def names() -> list[str]:
            return [str(a["name"]) for a in alpha_service.list_all(env.settings)]

        def latest() -> dict[str, Any]:
            return {n: r["metrics"] for n, r in library.latest_runs(env.store).items()}

        document = _run(
            env,
            lambda service: slot.read(
                env.settings,
                service,
                account,
                source=choices,
                query=query,
                alphas=names,
                latest=latest,
            ),
        )
        return Result("vt.live.slot.v1", document, _text(document))
