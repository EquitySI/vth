"""The append-only execution journal of Spec 35 section 11.

One file per account: ``<home>/connectors/<stem>.exec.jsonl``, with the stem of
``account_files.account_stem``. It records what
never reached the service (the plan, each child as it was priced, skipped and failed slices, the
terminal row) and is not an audit: ``ConnectorService`` writes the money rows. A corrupted plan
row is ``EXEC_PARENT_CONFLICT`` and nothing is sent.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from vector_trading.connectors.account_files import account_file
from vector_trading.connectors.base import CONTRACT_REVISION
from vector_trading.connectors.models import OrderStatus, OrderType, TimeInForce
from vector_trading.services.execution.errors import ExecutionParentConflict
from vector_trading.services.execution.models import Child, ParentOrder, Slice, iso_z
from vector_trading.services.execution.plan import content_hash

#: Every journal row carries this schema; the plan row has the same schema and its own fields.
JOURNAL_SCHEMA = "vt.exec.journal.v1"
PLAN_SCHEMA = JOURNAL_SCHEMA

__all__ = ["JOURNAL_SCHEMA", "ExecJournal", "journal_path", "plan_document"]

logger = logging.getLogger(__name__)

_HASH = re.compile(r"^[0-9a-f]{64}$")
_PLAN_FIELDS = (
    "at",
    "parent_id",
    "attempt",
    "content_hash",
    "connector",
    "account",
    "symbol",
    "side",
    "qty",
    "window",
    "algo",
    "options",
    "slices",
    "contract_revision",
)
_SLICE_FIELDS = ("index", "due_at", "qty", "price_rule", "price", "weight")


def journal_path(home: Path, connector: str, account: str) -> Path:
    """``<home>/connectors/<stem>.exec.jsonl``, the stem of ``account_files.account_stem``."""
    return account_file(Path(home) / "connectors", connector, account, ".exec.jsonl")


def plan_document(
    *,
    parent: ParentOrder,
    slices: tuple[Slice, ...],
    attempt: int,
    at: datetime,
    profile: str,
) -> dict[str, Any]:
    """The journal's plan row, ready to append; every money field is a string."""
    connector, _, account = parent.account.partition(":")
    return {
        "schema": PLAN_SCHEMA,
        "row": "plan",
        "at": iso_z(at),
        "parent_id": parent.parent_id,
        "attempt": attempt,
        "content_hash": content_hash(parent, slices),
        "connector": connector,
        "account": account,
        "symbol": parent.symbol,
        "side": parent.side.value,
        "qty": str(parent.qty),
        "window": parent.window.to_dict(),
        "algo": parent.algo,
        "options": dict(parent.options),
        "slices": [item.to_dict() for item in slices],
        "profile": profile,
        "contract_revision": CONTRACT_REVISION,
    }


def _conflict(path: Path, line: int, parent_id: str, reason: str) -> ExecutionParentConflict:
    return ExecutionParentConflict(
        f"the execution journal '{path}' cannot be proven at line {line} ({reason}); "
        "nothing was sent. Move the file aside to start a new attempt.",
        details={
            "parent_id": parent_id,
            "reason": reason,
            "path": str(path),
            "line": line,
        },
    )


class ExecJournal:
    """Append and read one account's execution journal; every write is flushed and ``fsync``ed."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    # ------------------------------------------------------------------ writing

    def append(self, row: dict[str, Any]) -> None:
        """Append one ``\\n``-terminated JSON row, created ``0600`` and durable on return.

        One ``write`` may take only a part of the row, so it is repeated until the row is whole.
        """
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        body = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        descriptor = os.open(
            self.path,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        try:
            view = memoryview((body + "\n").encode("utf-8"))
            while view:
                view = view[os.write(descriptor, view) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    # ------------------------------------------------------------------ reading

    def read(self, parent_id: str = "") -> list[dict[str, Any]]:
        """Every valid row; a malformed line or plan row is ``EXEC_PARENT_CONFLICT``.

        A final line without ``\\n`` is truncated and therefore unreadable, even when it happens
        to parse: a half-written plan cannot be proven. An unknown ``row`` value is skipped with
        a warning, so a newer core's rows do not block an older one.
        """
        if not self.path.exists():
            return []
        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            raise ExecutionParentConflict(
                f"the execution journal '{self.path}' cannot be read ({type(exc).__name__}); "
                "nothing was sent.",
                details={
                    "parent_id": "",
                    "reason": "plan_unreadable",
                    "path": str(self.path),
                    "line": 0,
                },
            ) from None
        rows: list[dict[str, Any]] = []
        for number, chunk in enumerate(raw.splitlines(keepends=True), start=1):
            if not chunk.endswith(b"\n"):
                raise _conflict(self.path, number, parent_id, "plan_unreadable")
            try:
                text = chunk.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                raise _conflict(self.path, number, parent_id, "plan_unreadable") from None
            if not text.strip():
                raise _conflict(self.path, number, parent_id, "plan_unreadable")
            try:
                row = json.loads(text)
            except ValueError:
                raise _conflict(self.path, number, parent_id, "plan_unreadable") from None
            if not isinstance(row, dict) or "row" not in row:
                raise _conflict(self.path, number, parent_id, "plan_unreadable")
            kind = row.get("row")
            if not isinstance(kind, str):
                raise _conflict(self.path, number, parent_id, "plan_unreadable")
            if kind == "plan":
                self._check_plan(row, number)
            elif kind not in _KNOWN_ROWS:
                logger.warning(
                    "execution journal %s line %d: unknown row %r skipped", self.path, number, kind
                )
                continue
            row["_line"] = number
            rows.append(row)
        return rows

    def _check_plan(self, row: dict[str, Any], line: int) -> None:
        missing = [name for name in _PLAN_FIELDS if name not in row]
        if missing:
            raise _conflict(self.path, line, str(row.get("parent_id", "")), "plan_unreadable")
        digest = row.get("content_hash")
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise _conflict(self.path, line, str(row.get("parent_id", "")), "plan_unreadable")
        slices = row.get("slices")
        if not isinstance(slices, list) or not all(isinstance(item, dict) for item in slices):
            raise _conflict(self.path, line, str(row.get("parent_id", "")), "plan_unreadable")
        for item in slices:
            if any(name not in item for name in _SLICE_FIELDS):
                raise _conflict(self.path, line, str(row.get("parent_id", "")), "plan_unreadable")

    def plan(
        self, rows: list[dict[str, Any]], parent_id: str, expected_hash: str
    ) -> dict[str, Any] | None:
        """The persisted plan for ``parent_id``, or ``None``; a different hash is a conflict."""
        for row in rows:
            if row.get("row") == "profile_plan" and row.get("parent_id") == parent_id:
                raise ExecutionParentConflict(
                    f"parent '{parent_id}' follows an execution profile; nothing was sent. "
                    "Use a new --parent-id.",
                    details={"parent_id": parent_id, "reason": "content_mismatch"},
                )
            if row.get("row") != "plan" or row.get("parent_id") != parent_id:
                continue
            if row.get("content_hash") != expected_hash:
                raise ExecutionParentConflict(
                    f"parent '{parent_id}' was planned with different content "
                    f"({row.get('content_hash')} != {expected_hash}); nothing was sent. "
                    "Use a new --parent-id or restore the original plan.",
                    details={
                        "parent_id": parent_id,
                        "reason": "content_mismatch",
                        "path": str(self.path),
                        "line": int(row.get("_line", 0)),
                    },
                )
            return row
        return None

    def priced(
        self, rows: list[dict[str, Any]], parent_id: str, slices: tuple[Slice, ...]
    ) -> dict[int, Child]:
        """The children that an earlier attempt priced, by index, each as it was handed over.

        A row that is no child of the plan is a conflict: what was sent cannot be proven.
        """
        found: dict[int, Child] = {}
        for row in rows:
            if row.get("row") != "slice_priced" or row.get("parent_id") != parent_id:
                continue
            child = _child(row)
            planned = child is not None and child.index < len(slices)
            if child is None or not planned or child.qty != slices[child.index].qty:
                raise _conflict(self.path, int(row.get("_line", 0)), parent_id, "plan_unreadable")
            found.setdefault(child.index, child)
        return found

    def sent(self, rows: list[dict[str, Any]], parent_id: str) -> dict[str, str]:
        """The last status word of each child that an earlier attempt knows to be sent, by id."""
        found: dict[str, str] = {}
        for row in rows:
            if row.get("parent_id") != parent_id:
                continue
            if row.get("row") in ("slice_sent", "slice_duplicate"):
                found[str(row.get("client_order_id"))] = str(row.get("order_status"))
            elif row.get("row") == "cancel_sent":
                found[str(row.get("client_order_id"))] = OrderStatus.CANCELED.value
        return found

    def next_attempt(self, rows: list[dict[str, Any]], parent_id: str) -> int:
        """One more than the ``run_started`` rows of this parent; the first run is attempt 1."""
        return 1 + sum(
            1
            for row in rows
            if row.get("row") == "run_started" and row.get("parent_id") == parent_id
        )


def _child(row: dict[str, Any]) -> Child | None:
    """The child of a ``slice_priced`` row, or ``None`` when the row does not hold one."""
    qty, price = row.get("qty"), row.get("price")
    if not isinstance(qty, str) or not (price is None or isinstance(price, str)):
        return None
    try:
        return Child(
            index=row["index"],
            qty=Decimal(qty),
            price=None if price is None else Decimal(price),
            order_type=OrderType(row["order_type"]),
            tif=TimeInForce(row["tif"]),
        )
    except (ArithmeticError, KeyError, TypeError, ValueError):
        return None


_KNOWN_ROWS = frozenset(
    {
        "run_started",
        "slice_due",
        "slice_priced",
        "slice_sent",
        "slice_skipped",
        "slice_failed",
        "slice_duplicate",
        "cancel_sent",
        "run_done",
        "run_expired",
        "run_stopped",
        # The rows of a run by an execution profile (``profile_journal``).
        "profile_plan",
        "profile_started",
        "profile_order",
        "profile_sent",
        "profile_not_sent",
        "profile_filled",
        "profile_take_back",
        "profile_taken_back",
        "profile_settled",
        "profile_waits",
        "profile_done",
        "profile_expired",
        "profile_stopped",
    }
)
