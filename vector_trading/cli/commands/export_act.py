"""``export act`` and ``export actions``: grant, list and revoke a key's permission to act, and
list, show, deny and log its proposals (Spec 38 section 7.4).

``export act grant`` is not a gateway command: only a person in a terminal creates a grant. No
output holds a key, a hash, a body, a digest, a nonce or a code.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotations. The act store and the connector service are imported inside the commands, so
``vth --help`` stays light.
"""

import types
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.services.export_keys import KeyStore, export_dir

if TYPE_CHECKING:
    from vector_trading.connectors.service import ConnectorService
    from vector_trading.services.export.act import ActStore, Grant, Proposal

act_app = typer.Typer(
    help="Grant, list and revoke a key's permission to act.", no_args_is_help=True
)
actions_app = typer.Typer(
    help="List, show, deny and log the proposals of acting keys.", no_args_is_help=True
)

GRANT_SCHEMA = "vt.export.act.grant.v1"
GRANTS_SCHEMA = "vt.export.act.grants.v1"
REVOKE_SCHEMA = "vt.export.act.revoke.v1"
ACTIONS_SCHEMA = "vt.export.actions.v1"
ACTION_SCHEMA = "vt.export.action.v1"
LOG_SCHEMA = "vt.export.actions.log.v1"

__all__ = ["add"]


def _act() -> types.ModuleType:
    from vector_trading.services.export import act

    return act


def _now() -> datetime:
    return datetime.now(UTC)


def _keys(env: Env) -> KeyStore:
    return KeyStore(export_dir(env.settings.home) / "keys.sqlite3")


def _store(env: Env) -> "ActStore":
    act = _act()
    store: ActStore = act.ActStore(act.act_db_path(env.settings.home), _keys(env), _now)
    return store


def _actor(env: Env) -> str:
    """``gateway`` for a call through ``POST /api/v1/cli``, else ``terminal``."""
    return "gateway" if env.call.capture else "terminal"


def _refused(code: str, message: str, **details: Any) -> Exception:
    error: Exception = _act().ActRefused(code, message, details)
    return error


def _printable(value: Any) -> Any:
    """A text cell with every character outside printable ASCII as ``?``."""
    if not isinstance(value, str):
        return value
    return "".join(ch if " " <= ch <= "~" else "?" for ch in value)


def _active_key_id(keys: KeyStore, id_or_name: str) -> str:
    """The id of the active key with this exact id, else of the active key of this name."""
    now = _now()
    listed = keys.list()
    for key in listed:
        if key.id == id_or_name and keys.is_active(key.id, now):
            return key.id
    for key in listed:
        if key.name == id_or_name and keys.is_active(key.id, now):
            return key.id
    raise _refused("ACT_INVALID", "no active export key has this id or name", field="key")


def _any_key_id(keys: KeyStore, id_or_name: str, grants: "ActStore | None" = None) -> str:
    """The id of a key with this exact id or name, active or not (a name not revoked first);
    else the text itself, which with ``grants`` must be a key id an act grant names."""
    listed = keys.list()
    for key in listed:
        if key.id == id_or_name:
            return key.id
    named = sorted((key for key in listed if key.name == id_or_name), key=lambda k: k.revoked)
    if named:
        return named[0].id
    if grants is not None and not grants.grants(key_id=id_or_name, include_inactive=True):
        raise _refused("ACT_NOT_FOUND", "no export key or act grant has this id or name")
    return id_or_name


def _symbol_flags(values: list[str]) -> dict[str, str]:
    """``SYMBOL=MAX_QTY`` flags as a map; a repeated symbol or a missing part is a usage error."""
    parsed: dict[str, str] = {}
    for value in values:
        symbol, sep, max_qty = value.partition("=")
        if not sep or not symbol or not max_qty:
            raise typer.BadParameter(f"{_printable(value)!r}: write --symbol SYMBOL=MAX_QTY")
        if symbol in parsed:
            raise typer.BadParameter(f"--symbol {_printable(symbol)} is given twice")
        parsed[symbol] = max_qty
    return parsed


def _limits_text(grant: "Grant") -> list[tuple[str, Any]]:
    quote = grant.quote
    return [
        ("Max order value", f"{_text(grant.max_order_value)} {quote}"),
        ("Max orders per day", grant.max_orders_per_day),
        ("Max notional per day", f"{_text(grant.max_notional_per_day)} {quote}"),
        ("Max pending", grant.max_pending),
    ]


def _text(value: Decimal) -> str:
    text: str = _act().decimal_text(value)
    return text


def _grant_text(grant: "Grant", usage: dict[str, Any] | None = None) -> str:
    symbols = [
        {"symbol": name, "base": item.base, "quote": item.quote, "max_qty": _text(item.max_qty)}
        for name, item in sorted(grant.symbols.items())
    ]
    record = render.record(
        [
            ("Grant", grant.id),
            ("Key", grant.key_id),
            ("Account", grant.account),
            ("Mode", "DRY RUN ONLY" if grant.mode == "dry-run" else "SEND"),
            ("State", grant.state),
            *_limits_text(grant),
            ("Time in force", ", ".join(grant.tifs)),
            ("Cancels", "allowed" if grant.allow_cancel else "not allowed"),
            ("Created", grant.created_at),
            ("Expires", grant.expires_at),
        ]
    )
    table = render.table(
        [{k: _printable(v) for k, v in row.items()} for row in symbols],
        [
            ("symbol", "Symbol", "l"),
            ("base", "Base", "l"),
            ("quote", "Quote", "l"),
            ("max_qty", "Max qty per order", "r"),
        ],
    )
    blocks = [record, render.section("Symbols (buy limit orders only)", table)]
    if usage is not None:
        blocks.append(
            render.section(
                "Today (UTC)",
                render.record(
                    [
                        ("Orders", usage["orders"]),
                        ("Notional", f"{usage['notional']} {grant.quote}"),
                        ("Pending", usage["pending"]),
                    ]
                ),
            )
        )
    return render.join(*blocks)


_GRANT_COLUMNS: list[render.Column] = [
    ("id", "Grant", "l"),
    ("key_id", "Key", "l"),
    ("account", "Account", "l"),
    ("mode", "Mode", "l"),
    ("state", "State", "l"),
    ("symbols", "Symbols", "l"),
    ("max_order_value", "Max order value", "r"),
    ("orders", "Orders today", "r"),
    ("notional", "Notional today", "r"),
    ("pending", "Pending", "r"),
    ("expires_at", "Expires", "l"),
]

_PROPOSAL_COLUMNS: list[render.Column] = [
    ("id", "Proposal", "l"),
    ("key_id", "Key", "l"),
    ("account", "Account", "l"),
    ("what", "Action", "l"),
    ("order_value", "Value", "r"),
    ("state", "State", "l"),
    ("created_at", "Created", "l"),
]

_CALL_COLUMNS: list[render.Column] = [
    ("seq", "#", "r"),
    ("at", "At", "l"),
    ("key_id", "Key", "l"),
    ("tool", "Tool", "l"),
    ("proposal_id", "Proposal", "l"),
    ("result", "Result", "l"),
    ("peer", "Peer", "l"),
]


def _what(proposal: "Proposal") -> str:
    if proposal.action == "cancel":
        return f"CANCEL {proposal.target}"
    return f"BUY LIMIT {proposal.qty} {proposal.symbol} @ {proposal.limit_price} {proposal.tif}"


def _proposal_row(proposal: "Proposal") -> dict[str, Any]:
    value = None if proposal.order_value is None else f"{proposal.order_value} {proposal.quote}"
    row = {
        "id": proposal.id,
        "key_id": proposal.key_id,
        "account": proposal.account,
        "what": _what(proposal),
        "order_value": value,
        "state": proposal.state,
        "created_at": proposal.created_at,
    }
    return {k: _printable(v) for k, v in row.items()}


def _proposals_text(proposals: "list[Proposal]", empty: str) -> str:
    if not proposals:
        return empty
    return render.table([_proposal_row(p) for p in proposals], _PROPOSAL_COLUMNS)


def _action_text(proposal: "Proposal", calls: list[dict[str, Any]]) -> str:
    value = "-" if proposal.order_value is None else f"{proposal.order_value} {proposal.quote}"
    record = render.record(
        [
            (k, _printable(v))
            for k, v in [
                ("Proposal", proposal.id),
                ("Key", proposal.key_id),
                ("Account", proposal.account),
                ("Grant", proposal.grant_id),
                ("Mode", "DRY RUN ONLY" if proposal.mode == "dry-run" else "SEND"),
                ("Action", _what(proposal)),
                ("Order value", value),
                ("Client order id", proposal.client_order_id),
                ("State", proposal.state),
                ("Created", proposal.created_at),
                ("Expires", proposal.expires_at),
                ("Decided", proposal.decided_at or "-"),
                ("Decided by", proposal.decided_by or "-"),
            ]
        ]
    )
    rows = [{k: _printable(v) for k, v in call.items() if k != "detail"} for call in calls]
    return render.join(record, render.section("Calls", render.table(rows, _CALL_COLUMNS)))


def _limit_option(low: int, high: int, default: int, what: str) -> Any:
    return typer.Option("--limit", min=low, max=high, help=f"At most N {what} ({default}).")


def add(export_app: typer.Typer) -> None:
    export_app.add_typer(act_app, name="act")
    export_app.add_typer(actions_app, name="actions")

    @cmd(act_app, "grant", GRANT_SCHEMA, group="export act", gateway=False)
    def grant_cmd(
        env: Env,
        key: Annotated[str, typer.Argument(metavar="KEY", help="Export key id or name.")],
        account: Annotated[
            str, typer.Argument(metavar="ACCOUNT", help="The account, <connector>:<account>.")
        ],
        symbol: Annotated[
            list[str] | None,
            typer.Option(
                "--symbol",
                help="SYMBOL=MAX_QTY: a symbol the key may buy and the most one order may buy "
                "(repeat, 1 to 10, one quote currency).",
            ),
        ] = None,
        max_order_value: Annotated[
            str | None,
            typer.Option("--max-order-value", help="Most one order may pay, in the quote."),
        ] = None,
        max_orders_per_day: Annotated[
            int | None,
            typer.Option("--max-orders-per-day", min=1, help="Orders per UTC day."),
        ] = None,
        max_notional_per_day: Annotated[
            str | None,
            typer.Option("--max-notional-per-day", help="Value per UTC day, in the quote."),
        ] = None,
        max_pending: Annotated[
            int, typer.Option("--max-pending", min=1, max=20, help="Proposals waiting at once.")
        ] = 3,
        expires_hours: Annotated[
            int, typer.Option("--expires-hours", min=1, max=720, help="Expire after H hours.")
        ] = 24,
        mode: Annotated[
            str, typer.Option("--mode", help="dry-run (nothing is sent) or send.")
        ] = "dry-run",
        allow_cancel: Annotated[
            bool, typer.Option("--allow-cancel", help="Also propose cancels of its own orders.")
        ] = False,
    ) -> Result:
        """Let an export key propose buy limit orders on one account; a person confirms each."""
        if not symbol:
            raise typer.BadParameter("give at least one --symbol SYMBOL=MAX_QTY")
        if max_order_value is None or max_orders_per_day is None or max_notional_per_day is None:
            raise typer.BadParameter(
                "--max-order-value, --max-orders-per-day and --max-notional-per-day are required"
            )
        if mode not in ("dry-run", "send"):
            raise typer.BadParameter("--mode is dry-run or send")
        flags = _symbol_flags(symbol)
        act = _act()
        if not act.ACCOUNT_RE.fullmatch(account):
            raise _refused(
                "ACT_INVALID", "the account must be '<connector>:<account>'", field="account"
            )
        key_id = _active_key_id(_keys(env), key)
        view, listed = _account_and_instruments(env, account)
        instruments = {item["symbol"]: item for item in listed}
        symbols: dict[str, Any] = {}
        for name, max_qty in flags.items():
            item = instruments.get(name)
            if item is None:
                raise _refused(
                    "ACT_INVALID",
                    "the account's instrument list does not hold this symbol",
                    field="symbol",
                )
            if not isinstance(max_qty, str) or not act.DECIMAL_RE.fullmatch(max_qty):
                raise _refused("ACT_INVALID", "max_qty must be a positive decimal", field="max_qty")
            symbols[name] = act.GrantSymbol(
                base=str(item["base"]), quote=str(item["quote"]), max_qty=Decimal(max_qty)
            )
        made: Grant = _store(env).grant(
            key_id,
            account,
            caps=view,
            symbols=symbols,
            tifs=_tifs(view),
            mode=mode,
            max_order_value=max_order_value,
            max_orders_per_day=max_orders_per_day,
            max_notional_per_day=max_notional_per_day,
            max_pending=max_pending,
            allow_cancel=allow_cancel,
            expires_hours=expires_hours,
        )
        data = made.to_dict()
        return Result(GRANT_SCHEMA, data, lambda: _grant_text(made))

    @cmd(act_app, "list", GRANTS_SCHEMA, group="export act")
    def list_cmd(
        env: Env,
        include_all: Annotated[
            bool, typer.Option("--all", help="Also revoked and expired grants.")
        ] = False,
    ) -> Result:
        """List act grants with today's usage."""
        store = _store(env)
        rows: list[dict[str, Any]] = []
        text_rows: list[dict[str, Any]] = []
        for grant in store.grants(include_inactive=include_all):
            usage = store.usage(grant.id).to_dict()
            rows.append({**grant.to_dict(), "usage": usage})
            text_rows.append(
                {
                    "id": grant.id,
                    "key_id": grant.key_id,
                    "account": _printable(grant.account),
                    "mode": grant.mode,
                    "state": grant.state,
                    "symbols": ", ".join(sorted(grant.symbols)),
                    "max_order_value": f"{_text(grant.max_order_value)} {grant.quote}",
                    "orders": f"{usage['orders']}/{grant.max_orders_per_day}",
                    "notional": f"{usage['notional']} {grant.quote}",
                    "pending": f"{usage['pending']}/{grant.max_pending}",
                    "expires_at": grant.expires_at,
                }
            )
        if text_rows:
            text = render.table(text_rows, _GRANT_COLUMNS)
        else:
            text = "No act grants. A person grants one in a terminal: vth export act grant"
        return Result(GRANTS_SCHEMA, {"grants": rows}, text)

    @cmd(act_app, "revoke", REVOKE_SCHEMA, group="export act")
    def revoke_cmd(
        env: Env,
        grant_id: Annotated[
            str | None, typer.Argument(metavar="GRANT_ID", help="The grant to revoke.")
        ] = None,
        key: Annotated[
            str | None, typer.Option("--key", help="Revoke every grant of this key.")
        ] = None,
        revoke_all: Annotated[bool, typer.Option("--all", help="Revoke every grant.")] = False,
    ) -> Result:
        """Revoke act grants now and void their pending proposals."""
        if sum([grant_id is not None, key is not None, revoke_all]) != 1:
            raise typer.BadParameter("pass a GRANT_ID, --key KEY or --all, exactly one")
        store = _store(env)
        actor = _actor(env)
        if key is not None:
            done = store.revoke(key_id=_any_key_id(_keys(env), key, store), actor=actor)
        elif revoke_all:
            done = store.revoke(all=True, actor=actor)
        else:
            done = store.revoke(grant_id=grant_id, actor=actor)
        data = {
            "revoked": list(done.revoked),
            "voided": list(done.voided),
            "in_flight": [p.to_dict() for p in done.in_flight],
            "maybe_open": [p.to_dict() for p in done.maybe_open],
        }
        return Result(REVOKE_SCHEMA, data, lambda: _revoke_text(done))

    @cmd(actions_app, "list", ACTIONS_SCHEMA, group="export actions")
    def actions_list_cmd(
        env: Env,
        state: Annotated[str | None, typer.Option("--state", help="Only this state.")] = None,
        key: Annotated[str | None, typer.Option("--key", help="Only this key.")] = None,
        limit: Annotated[int, _limit_option(1, 200, 50, "proposals")] = 50,
    ) -> Result:
        """List proposals, newest first."""
        store = _store(env)
        key_id = None if key is None else _any_key_id(_keys(env), key)
        found = store.proposals(key_id=key_id, state=state, limit=limit)
        data = {"proposals": [p.to_dict() for p in found]}
        return Result(ACTIONS_SCHEMA, data, lambda: _proposals_text(found, "No proposals."))

    @cmd(actions_app, "show", ACTION_SCHEMA, group="export actions")
    def actions_show_cmd(
        env: Env,
        proposal_id: Annotated[str, typer.Argument(metavar="ID", help="The proposal id.")],
    ) -> Result:
        """Show one proposal and its calls."""
        store = _store(env)
        found = store.get(proposal_id)
        if found is None:
            raise _refused("ACT_NOT_FOUND", "no such proposal")
        return _action_result(store, found)

    @cmd(actions_app, "deny", ACTION_SCHEMA, group="export actions")
    def actions_deny_cmd(
        env: Env,
        proposal_id: Annotated[str, typer.Argument(metavar="ID", help="The proposal id.")],
    ) -> Result:
        """Deny a pending proposal; nothing is sent."""
        store = _store(env)
        return _action_result(store, store.deny(proposal_id, _actor(env)))

    @cmd(actions_app, "log", LOG_SCHEMA, group="export actions")
    def actions_log_cmd(
        env: Env,
        key: Annotated[str | None, typer.Option("--key", help="Only this key.")] = None,
        since: Annotated[
            str | None, typer.Option("--since", help="Only calls at or after this ISO time.")
        ] = None,
        limit: Annotated[int, _limit_option(1, 500, 100, "calls")] = 100,
    ) -> Result:
        """The acting-call log, newest first: every call, refusals included."""
        store = _store(env)
        key_id = None if key is None else _any_key_id(_keys(env), key)
        rows = [c.to_dict() for c in store.calls(key_id=key_id, since=_since(since), limit=limit)]
        if rows:
            text = render.table(
                [{k: _printable(v) for k, v in r.items() if k != "detail"} for r in rows],
                _CALL_COLUMNS,
            )
        else:
            text = "No acting calls."
        return Result(LOG_SCHEMA, {"calls": rows}, text)

    @cmd(actions_app, "confirm", ACTION_SCHEMA, group="export actions", gateway=False)
    def actions_confirm_cmd(
        env: Env,
        proposal_id: Annotated[str, typer.Argument(metavar="ID", help="The proposal id.")],
    ) -> Result:
        """Confirm a proposal in this terminal: type its code to send it once."""
        from vector_trading.cli.commands.connectors import _run
        from vector_trading.services.execution.profile_choice import single_order_checks
        from vector_trading.services.export import act_send

        if env.call.capture:
            raise _refused("ACT_NEEDS_TERMINAL", act_send.NEEDS_TERMINAL)
        try:
            with act_send.open_terminal(lambda: bool(env.cancel.cancelled)) as tty:
                store = _store(env)
                names = {key.id: key.name for key in _keys(env).list()}
                done = _run(env, lambda service: act_send.confirm(
                        store, service, proposal_id, read_code=tty.read_code, show=tty.show,
                        clock=_now, key_name=names.get,
                        more_checks=lambda key: single_order_checks(env.settings, key),
                    ), actor="export",
                )  # fmt: skip
        except Exception as error:
            act_send.printable(error)
            raise
        return Result(ACTION_SCHEMA, done.to_dict(), done.text, exit_code=done.exit_code)


def _account_and_instruments(env: Env, account: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The account view (no venue call) and, unless it is LIVE, its instrument list (the one
    venue read of a grant; the fake makes none)."""
    from vector_trading.cli.commands.connectors import _run

    async def work(service: "ConnectorService") -> tuple[dict[str, Any], list[dict[str, Any]]]:
        view = service.get_account(account)
        if view.get("environment") == "LIVE" and not _act().LIVE_ACT_ALLOWED:
            raise _refused(
                "ACT_LIVE_REFUSED",
                "acting on a LIVE account is not allowed in this version",
                account=account,
            )
        return view, await service.instruments(account)

    return _run(env, work)


def _tifs(view: dict[str, Any]) -> list[str]:
    """``Capabilities.tifs`` of the class the registry serves for the account; no venue call."""
    from vector_trading.connectors import registry
    from vector_trading.connectors.errors import ConnectorEnvironmentUnavailable, ConnectorNotFound
    from vector_trading.connectors.models import Environment

    try:
        environment = Environment(str(view.get("environment")))
    except ValueError:
        raise _refused(
            "ACT_INVALID", "the account's environment is not known", field="environment"
        ) from None
    try:
        cls = registry.resolve_account(str(view.get("connector")), environment)
    except (ConnectorEnvironmentUnavailable, ConnectorNotFound):
        raise _refused("ACT_INVALID", "no connector serves this account", field="account") from None
    return [item.value for item in cls.capabilities.tifs]


def _since(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise typer.BadParameter(
            "--since is an ISO-8601 time such as 2026-11-30T00:00:00Z"
        ) from None
    if moment.tzinfo is None:
        raise typer.BadParameter("--since needs a time zone, such as Z")
    return moment


def _action_result(store: "ActStore", proposal: "Proposal") -> Result:
    calls = [c.to_dict() for c in store.proposal_calls(proposal.id)]
    data = {"proposal": proposal.to_dict(), "calls": calls}
    return Result(ACTION_SCHEMA, data, lambda: _action_text(proposal, calls))


def _revoke_text(done: Any) -> str:
    lines = [
        f"Revoked {len(done.revoked)} grant(s); voided {len(done.voided)} pending proposal(s).",
    ]
    if done.in_flight:
        lines.append("")
        lines.append("Already confirmed, its venue call may still run:")
        lines.extend(
            f"  {p.id} {_printable(p.account)} {_printable(_what(p))}" for p in done.in_flight
        )
    accounts = sorted({p.account for p in [*done.in_flight, *done.maybe_open]})
    if done.maybe_open:
        lines.append("")
        lines.append("Sent GTC or DAY orders that may still rest at the venue; cancel each with:")
        lines.extend(
            f"  vth connectors cancel {_printable(p.account)} --client-order-id "
            f"{_printable(p.client_order_id)}"
            for p in done.maybe_open
        )
    if accounts:
        lines.append("")
        lines.append("Check the open orders of each account:")
        lines.extend(f"  vth connectors orders {_printable(a)} --open" for a in accounts)
    lines.append("")
    lines.append(
        "Orders with an UNKNOWN outcome are not listed: vth export actions list --state UNKNOWN"
    )
    return "\n".join(lines)
