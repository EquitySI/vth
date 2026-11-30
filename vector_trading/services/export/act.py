"""Act grants, proposals and the acting-call log of the live export (Spec 38 section 7.4).

``ActStore`` keeps three tables in ``<home>/export/act.sqlite3`` (mode 0600): ``grants`` (a
key's permission to propose on one account), ``proposals`` (each a buy limit order or a cancel,
waiting for a person) and ``calls`` (every acting call, refusals included).

Rules this module holds:

* acting is off until a terminal command calls :meth:`ActStore.grant`; a LIVE account is refused
  while ``LIVE_ACT_ALLOWED`` is ``False``;
* an order is always a buy limit: ``side``, ``type`` and ``reduce_only`` are set here, never taken
  from the caller, and there is no ``reference_price``, so every limit checks
  ``qty x limit_price``, the most the order can pay;
* money is ``Decimal`` in ``valuation.EXACT``; a value that would round is refused;
* every write runs in ``BEGIN IMMEDIATE`` (one writer across processes), so the limits and the
  single use of :meth:`ActStore.begin` hold between processes; no venue or connector call is
  made here, so none runs inside a transaction;
* no :class:`Proposal`, :class:`CallRow` or refusal carries the key, the body, the digest, the
  nonce or the code; only :meth:`ActStore.body` and :meth:`ActStore.code` return them, for the
  terminal confirm.

The clock is injected; no web types and no printing.
"""

from __future__ import annotations

import contextlib
import json
import secrets
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from vector_trading.services.export import act_sql as sql
from vector_trading.services.export.act_model import (
    ActRefused,
    CallRow,
    Grant,
    GrantSymbol,
    KeyCheck,
    Proposal,
    RevokeResult,
    Tx,
    Usage,
    call_of,
    decimal_text,
    format_time,
    grant_of,
    parse_time,
    proposal_of,
    utc_second,
)
from vector_trading.services.export.act_rules import (
    ACCOUNT_RE,
    CALL_DETAIL_KEYS,
    DECIMAL_RE,
    GRANT_MAX_HOURS,
    MAX_PENDING_LIMIT,
    MAX_SYMBOLS,
    REQUEST_ID_RE,
    STATES,
    active_grant,
    build_body,
    call_detail,
    canonical,
    check_cancel,
    check_code,
    check_finish,
    check_limits,
    check_outcome,
    check_rate,
    clean_peer,
    code_of,
    day_usage,
    digest_of,
    find_proposal,
    grant_state,
    grant_values,
    invalid,
    move_pending,
    no_grant,
    pending_count,
    proposal_row,
    revoke_result,
    row_proposal_id,
    same_request,
    sent_cancel_targets,
    sweep,
    target_account,
)
from vector_trading.services.export.act_sql import act_db_path

__all__ = [
    "CALLS_PER_MINUTE",
    "DECIMAL_RE",
    "GRANT_DEFAULT_HOURS",
    "GRANT_MAX_HOURS",
    "LIVE_ACT_ALLOWED",
    "MAX_PENDING_DEFAULT",
    "MAX_PENDING_LIMIT",
    "MAX_SYMBOLS",
    "PROPOSAL_TTL",
    "STALE_CONFIRMED",
    "STATES",
    "ActRefused",
    "ActStore",
    "CallRow",
    "Grant",
    "GrantSymbol",
    "KeyCheck",
    "Proposal",
    "RevokeResult",
    "Usage",
    "act_db_path",
    "decimal_text",
]

PROPOSAL_TTL: Final = timedelta(minutes=5)
GRANT_DEFAULT_HOURS: Final = 24
CALLS_PER_MINUTE: Final = 20
MAX_PENDING_DEFAULT: Final = 3
STALE_CONFIRMED: Final = timedelta(seconds=120)
#: OD-B: no acting on LIVE accounts. A later card with a money-path review flips it.
LIVE_ACT_ALLOWED: Final = False


class ActStore:
    """Grants, proposals and calls in one SQLite file (Spec 38 section 7.4).

    Each call opens its own connection (``timeout=5``); each write is one ``BEGIN IMMEDIATE``
    transaction that first expires ``PENDING`` proposals past ``expires_at`` and recovers
    ``CONFIRMED`` ones older than ``STALE_CONFIRMED``. A refusal of ``propose``, ``withdraw``,
    ``deny`` or ``begin`` commits its ``calls`` row (and a state the refusal sets, such as
    ``VOIDED``) and raises :class:`ActRefused`; any other error rolls the transaction back.
    """

    def __init__(self, path: Path, keys: KeyCheck, clock: Callable[[], datetime]) -> None:
        self.path = Path(path).resolve()
        self._keys = keys
        self._clock = clock
        self._ready = False

    def _connect(self) -> contextlib.closing[sqlite3.Connection]:
        return sql.connect(self.path)

    def _prepare(self) -> None:
        """Create the directory (0700) and the file (0600) before SQLite opens it, then the
        schema; once per store. Another process may have created the file but not yet the
        tables, so the schema runs even when the file exists. SQLite gives its journal the
        mode of the database file."""
        if self._ready:
            return
        sql.create_file(self.path)
        with self._connect() as conn:
            conn.executescript(sql.SCHEMA)
        self._ready = True

    @contextlib.contextmanager
    def _write(self) -> Iterator[Tx]:
        """One ``BEGIN IMMEDIATE`` transaction: the clock is read once the write lock is held,
        the sweep runs first, an ``ActRefused`` commits, anything else rolls back."""
        self._prepare()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                tx = Tx(conn, utc_second(self._clock()))
                sweep(tx, STALE_CONFIRMED)
                yield tx
            except ActRefused:
                conn.execute("COMMIT;")
                raise
            except BaseException:
                conn.execute("ROLLBACK;")
                raise
            conn.execute("COMMIT;")

    @contextlib.contextmanager
    def _read(self) -> Iterator[Tx | None]:
        """A read transaction, or ``None`` when the file does not exist (nothing is created)."""
        if not self.path.is_file():
            yield None
            return
        self._prepare()
        with self._connect() as conn:
            conn.execute("BEGIN;")
            try:
                yield Tx(conn, utc_second(self._clock()))
            finally:
                conn.execute("ROLLBACK;")

    def _call(
        self,
        tx: Tx,
        key_id: str | None,
        tool: str,
        result: str,
        peer: str,
        proposal_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        tx.conn.execute(
            sql.INSERT_CALL,
            (
                tx.at,
                key_id,
                tool,
                row_proposal_id(proposal_id),
                result,
                clean_peer(peer),
                json.dumps(call_detail(detail or {}), sort_keys=True),
            ),
        )

    @contextlib.contextmanager
    def _recorded(
        self,
        tx: Tx,
        key_id: str | None,
        tool: str,
        peer: str,
        proposal_id: str | None = None,
    ) -> Iterator[None]:
        """Write one ``calls`` row for an ``ActRefused`` raised in the block, then re-raise."""
        try:
            yield
        except ActRefused as refused:
            self._call(tx, key_id, tool, refused.code, peer, proposal_id, refused.details)
            raise

    def grant(
        self,
        key: str,
        account: str,
        *,
        caps: Mapping[str, Any],
        symbols: Mapping[str, GrantSymbol],
        tifs: Sequence[str],
        mode: str = "dry-run",
        max_order_value: Decimal | str,
        max_orders_per_day: int,
        max_notional_per_day: Decimal | str,
        max_pending: int = MAX_PENDING_DEFAULT,
        allow_cancel: bool = False,
        expires_hours: int = GRANT_DEFAULT_HOURS,
    ) -> Grant:
        """Let the key ``key`` (its id) propose on ``account``; only a terminal command calls it.

        ``caps`` is the account view of ``ConnectorService.get_account``; ``symbols`` come from
        the account's instrument list; ``tifs`` from the connector's capabilities.
        """
        if not ACCOUNT_RE.fullmatch(account):
            raise invalid("the account must be '<connector>:<account>'", field="account")
        if caps.get("key") != account:
            raise invalid("the account view is not of this account", field="account")
        if caps.get("environment") == "LIVE" and not LIVE_ACT_ALLOWED:
            raise ActRefused(
                "ACT_LIVE_REFUSED",
                "acting on a LIVE account is not allowed in this version",
                {"account": account},
            )
        values = grant_values(
            caps,
            symbols,
            tifs,
            mode=mode,
            expires_hours=expires_hours,
            max_pending=max_pending,
            max_order_value=max_order_value,
            max_orders_per_day=max_orders_per_day,
            max_notional_per_day=max_notional_per_day,
        )

        with self._write() as tx:
            if not self._keys.is_active(key, tx.now):
                raise invalid("the export key is not active", field="key")
            for row in tx.conn.execute(sql.SELECT_PAIR_OPEN, (key, account)).fetchall():
                if tx.now >= parse_time(row["expires_at"]):
                    tx.conn.execute(sql.REVOKE_GRANT, (tx.at, row["id"]))
                    continue
                raise ActRefused(
                    "ACT_STATE",
                    f"the key already has an active grant for '{account}' ({row['id']}); "
                    "revoke it first",
                    {"state": "active", "grant_id": str(row["id"])},
                )
            grant_id = "g_" + secrets.token_hex(5)
            expires_at = format_time(tx.now + timedelta(hours=expires_hours))
            tx.conn.execute(
                sql.INSERT_GRANT,
                (
                    grant_id,
                    key,
                    account,
                    mode,
                    int(bool(allow_cancel)),
                    decimal_text(values.max_order_value),
                    max_orders_per_day,
                    decimal_text(values.max_notional_per_day),
                    max_pending,
                    json.dumps(values.symbols, sort_keys=True),
                    values.quote,
                    json.dumps(list(values.tifs)),
                    tx.at,
                    expires_at,
                ),
            )
            self._call(
                tx, key, "export act grant", "ok", "terminal", None,
                {"grant_id": grant_id, "account": account, "mode": mode},
            )  # fmt: skip
            row = tx.conn.execute(sql.SELECT_GRANT, (grant_id,)).fetchone()
            return grant_of(row, "active")

    def grants(self, *, key_id: str | None = None, include_inactive: bool = False) -> list[Grant]:
        """Grants, newest first: the active ones, or every one with ``include_inactive``."""
        with self._read() as tx:
            if tx is None:
                return []
            found: list[Grant] = []
            for row in tx.conn.execute(sql.SELECT_GRANTS).fetchall():
                if key_id is not None and row["key_id"] != key_id:
                    continue
                state = grant_state(self._keys, row, tx.now)
                if state == "active" or include_inactive:
                    found.append(grant_of(row, state))
            return found

    def usage(self, grant_id: str) -> Usage:
        """Today's (UTC) orders, notional and pending proposals of the grant."""
        with self._read() as tx:
            if tx is None:
                return Usage(0, Decimal("0"), 0)
            orders, notional = day_usage(tx, grant_id)
            return Usage(orders, notional, pending_count(tx, grant_id))

    def revoke(
        self,
        *,
        grant_id: str | None = None,
        key_id: str | None = None,
        all: bool = False,
        actor: str,
    ) -> RevokeResult:
        """Revoke one grant, every grant of a key, or every grant; void their ``PENDING``
        proposals in the same transaction; list what is already beyond reach."""
        chosen = sum([grant_id is not None, key_id is not None, bool(all)])
        if chosen != 1:
            raise invalid("give a grant id, a key or all, exactly one", field="target")
        with self._write() as tx:
            rows = tx.conn.execute(sql.SELECT_GRANTS).fetchall()
            if grant_id is not None:
                rows = [row for row in rows if row["id"] == grant_id]
                if not rows:
                    raise no_grant(grant_id)
            elif key_id is not None:
                rows = [row for row in rows if row["key_id"] == key_id]
            revoked: list[str] = []
            voided: list[str] = []
            for row in sorted(rows, key=lambda item: str(item["id"])):
                gid = str(row["id"])
                if tx.conn.execute(sql.REVOKE_GRANT, (tx.at, gid)).rowcount:
                    revoked.append(gid)
                    self._call(
                        tx, str(row["key_id"]), "export act revoke", "ok", actor, None,
                        {"grant_id": gid, "account": str(row["account"])},
                    )  # fmt: skip
                ids = [
                    r["id"] for r in tx.conn.execute(sql.VOID_PENDING_OF_GRANT, (tx.at, actor, gid))
                ]
                voided.extend(sorted(str(i) for i in ids))
            grant_ids = json.dumps(sorted(str(row["id"]) for row in rows))
            proposals = [
                proposal_of(r)
                for r in tx.conn.execute(sql.SELECT_PROPOSALS_OF_GRANTS, (grant_ids,)).fetchall()
            ]
            return revoke_result(revoked, voided, proposals, sent_cancel_targets(tx))

    def propose(
        self,
        key_id: str,
        account: str | None,
        action: str,
        request_id: str,
        fields: Mapping[str, Any],
        peer: str,
    ) -> Proposal:
        """Store a ``PENDING`` proposal after the checks of Spec 38 section 7.4.2, in order.

        ``fields`` of an order are exactly ``symbol``, ``qty``, ``limit_price`` and ``tif``; of a
        cancel exactly ``target`` (an order proposal id), whose account is used when ``account``
        is ``None``.
        """
        tool = "propose_cancel" if action == "cancel" else "propose_order"
        with self._write() as tx, self._recorded(tx, key_id, tool, peer):
            if action not in ("order", "cancel"):
                raise invalid("action must be order or cancel", field="action")
            if action == "cancel" and account is None:
                account = target_account(tx, key_id, fields)
            if not isinstance(account, str) or not ACCOUNT_RE.fullmatch(account):
                raise invalid("account must be '<connector>:<account>'", field="account")
            grant = active_grant(self._keys, tx, key_id, account)
            check_rate(tx, key_id, CALLS_PER_MINUTE)
            if not isinstance(request_id, str) or not REQUEST_ID_RE.fullmatch(request_id):
                raise invalid(
                    "request_id: 8 to 64 letters, digits, _ or -, no export key", field="request_id"
                )
            stored = tx.conn.execute(sql.SELECT_BY_REQUEST, (key_id, request_id)).fetchone()
            if stored is not None:
                return self._replay(tx, stored, account, action, fields, tool, peer)
            body = build_body(action, account, fields, grant)
            if action == "cancel":
                check_cancel(tx, grant, key_id, account, body)
            value = check_limits(tx, grant, body, count_pending=True)
            proposal_id = "p" + secrets.token_hex(6)
            body["client_order_id"] = f"mcp-{proposal_id}"
            body["nonce"] = secrets.token_hex(16)
            text = canonical(body)
            tx.conn.execute(
                sql.INSERT_PROPOSAL,
                (
                    proposal_id,
                    key_id,
                    str(grant["id"]),
                    account,
                    action,
                    request_id,
                    text,
                    digest_of(text),
                    None if value is None else decimal_text(value),
                    tx.at,
                    format_time(tx.now + PROPOSAL_TTL),
                ),
            )
            self._call(tx, key_id, tool, "ok", peer, proposal_id, {"action": action})
            return proposal_of(proposal_row(tx, proposal_id))

    def _replay(
        self,
        tx: Tx,
        stored: sqlite3.Row,
        account: str,
        action: str,
        fields: Mapping[str, Any],
        tool: str,
        peer: str,
    ) -> Proposal:
        """The stored proposal for an equal body; ``ACT_REQUEST_ID_REUSED`` for another."""
        if not same_request(stored, account, action, fields):
            raise ActRefused(
                "ACT_REQUEST_ID_REUSED",
                "this request_id was used with another body; use a new request_id",
            )
        self._call(
            tx, str(stored["key_id"]), tool, "ok", peer, str(stored["id"]), {"action": action}
        )
        return proposal_of(stored)

    def withdraw(self, key_id: str, proposal_id: str, peer: str) -> Proposal:
        """The key's own ``PENDING`` proposal becomes ``WITHDRAWN``."""
        tool = "withdraw_proposal"
        with self._write() as tx, self._recorded(tx, key_id, tool, peer, proposal_id):
            row = find_proposal(tx, proposal_id)
            if row is None or row["key_id"] != key_id:
                raise ActRefused("ACT_NOT_FOUND", "no such proposal of this key")
            move_pending(tx, row, "WITHDRAWN", decided_by="client")
            self._call(tx, key_id, tool, "ok", peer, proposal_id, {"state": "WITHDRAWN"})
            return proposal_of(proposal_row(tx, proposal_id))

    def deny(self, proposal_id: str, actor: str) -> Proposal:
        """A person denies a ``PENDING`` proposal: ``DENIED``."""
        tool = "export actions deny"
        with self._write() as tx:
            row = find_proposal(tx, proposal_id)
            key_id = None if row is None else str(row["key_id"])
            with self._recorded(tx, key_id, tool, actor, proposal_id):
                if row is None:
                    raise ActRefused("ACT_NOT_FOUND", "no such proposal")
                move_pending(tx, row, "DENIED", decided_by=actor)
                self._call(tx, key_id, tool, "ok", actor, proposal_id, {"state": "DENIED"})
                return proposal_of(proposal_row(tx, proposal_id))

    def get(self, proposal_id: str) -> Proposal | None:
        """One proposal, or ``None``."""
        with self._read() as tx:
            if tx is None:
                return None
            row = find_proposal(tx, proposal_id)
            return None if row is None else proposal_of(row)

    def proposals(
        self, *, key_id: str | None = None, state: str | None = None, limit: int = 50
    ) -> list[Proposal]:
        """Proposals, newest first."""
        if state is not None and state not in STATES:
            raise invalid(f"state must be one of {', '.join(STATES)}", field="state")
        query, params = sql.proposals_query(key_id, state, limit)
        with self._read() as tx:
            if tx is None:
                return []
            return [proposal_of(row) for row in tx.conn.execute(query, params).fetchall()]

    def body(self, proposal_id: str) -> str:
        """The canonical body, nonce included; for the terminal confirm only (EVT-14)."""
        with self._read() as tx:
            if tx is None:
                raise ActRefused("ACT_NOT_FOUND", "no such proposal")
            return str(proposal_row(tx, proposal_id)["body"])

    def code(self, proposal_id: str) -> str:
        """The confirmation code ``XXXX-XXXX``; for the terminal confirm screen only (EVT-14)."""
        with self._read() as tx:
            if tx is None:
                raise ActRefused("ACT_NOT_FOUND", "no such proposal")
            return code_of(str(proposal_row(tx, proposal_id)["digest"]))

    def begin(self, proposal_id: str, code: str, actor: str) -> Proposal:
        """The single use of a proposal: ``PENDING`` becomes ``CONFIRMED`` when the typed code
        matches and the key, the grant and the limits still hold, in one transaction."""
        tool = "export actions confirm"
        with self._write() as tx:
            row = find_proposal(tx, proposal_id)
            key_id = None if row is None else str(row["key_id"])
            with self._recorded(tx, key_id, tool, actor, proposal_id):
                if row is None:
                    raise ActRefused("ACT_NOT_FOUND", "no such proposal")
                if row["state"] != "PENDING":
                    raise ActRefused(
                        "ACT_STATE",
                        f"the proposal is {row['state']}, not PENDING",
                        {"state": row["state"]},
                    )
                check_code(row, code)
                grant = tx.conn.execute(sql.SELECT_GRANT, (row["grant_id"],)).fetchone()
                if grant_state(self._keys, grant, tx.now) != "active":
                    tx.conn.execute(
                        sql.MOVE, ("VOIDED", tx.at, actor, None, proposal_id, "PENDING")
                    )
                    raise ActRefused(
                        "ACT_NOT_GRANTED",
                        "the key or its act grant is no longer active; the proposal is void",
                        {"state": "VOIDED"},
                    )
                body = json.loads(row["body"])
                check_limits(tx, grant, body, count_pending=False)
                tx.conn.execute(sql.MOVE, ("CONFIRMED", tx.at, actor, None, proposal_id, "PENDING"))
                self._call(tx, key_id, tool, "ok", actor, proposal_id, {"state": "CONFIRMED"})
                return proposal_of(proposal_row(tx, proposal_id))

    def finish(self, proposal_id: str, state: str, outcome: Mapping[str, Any]) -> Proposal:
        """Record a running confirm's outcome: ``CONFIRMED`` (or ``UNKNOWN`` set by the stale
        recovery) becomes ``CHECKED``, ``SENT``, ``FAILED`` or ``UNKNOWN``."""
        check_outcome(state, outcome)
        with self._write() as tx:
            row = proposal_row(tx, proposal_id)
            current = check_finish(row, state)
            text = json.dumps(dict(outcome), sort_keys=True)
            tx.conn.execute(sql.MOVE, (state, None, None, text, proposal_id, current))
            self._call(
                tx, str(row["key_id"]), "export actions confirm", "ok", "terminal", proposal_id,
                {"state": state},
            )  # fmt: skip
            return proposal_of(proposal_row(tx, proposal_id))

    def record_call(
        self,
        key_id: str | None,
        tool: str,
        result: str,
        peer: str,
        proposal_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        """Write one ``calls`` row, such as a refusal made before the store (EVT-15)."""
        extra = set(detail or {}) - CALL_DETAIL_KEYS
        if extra:
            raise ValueError(f"call detail keys not allowed: {sorted(extra)}")
        with self._write() as tx:
            self._call(tx, key_id, tool, result, peer, proposal_id, detail)

    def calls(
        self, *, key_id: str | None = None, since: datetime | None = None, limit: int = 100
    ) -> list[CallRow]:
        """Rows of the call log, newest first."""
        since_at = None if since is None else format_time(utc_second(since))
        query, params = sql.calls_query(key_id, since_at, limit)
        with self._read() as tx:
            if tx is None:
                return []
            return [call_of(row) for row in tx.conn.execute(query, params).fetchall()]

    def proposal_calls(self, proposal_id: str) -> list[CallRow]:
        """The ``calls`` rows of one proposal, oldest first."""
        with self._read() as tx:
            if tx is None:
                return []
            rows = tx.conn.execute(sql.SELECT_PROPOSAL_CALLS, (proposal_id,)).fetchall()
            return [call_of(row) for row in rows]
