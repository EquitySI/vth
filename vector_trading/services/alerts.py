"""In-app alerts: the ``alerts`` table of the home's store and its rules (Spec 30 section 14).

A producer hands :meth:`AlertStore.record` an event after its own change is stored. A write that
fails is logged and never reaches the producer. Every text is cleaned of file paths and
secret-shaped values before it is stored (14.3), so no answer to a paired device carries one.

:class:`AlertStore` opens the file on its own: it applies the migrations and nothing else, so
recording an alert never marks a running run ``interrupted`` as ``Store.__init__`` does.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError, StoreError, VectorTradingError
from vector_trading.fence import refuse_alpha_code
from vector_trading.services.store_migrate import migrate

log = logging.getLogger("vector_trading.alerts")

KINDS = frozenset(
    {
        "live_halted",
        "live_session_waiting",
        "live_session_back",
        "live_session_stopped",
        "paper_stopped",
        "paper_paused",
        "needs_sign_in",
        "run_finished",
        "run_failed",
        "examples_done",
    }
)
#: Lowest first.
SEVERITIES = ("info", "warning", "critical")

SUBJECT_LIMIT = 80
MESSAGE_LIMIT = 280
DETAILS_LIMIT = 2048  # bytes of JSON
REASON_LIMIT = 120  # a halt reason
PAGE_DEFAULT = 50
PAGE_MAX = 200
KEEP = 500
READ_DAYS = 30
MAX_DAYS = 90
BUSY_SECONDS = 5
BUSY_PAUSE_SECONDS = 0.002  # between two tries of a statement that found the file busy
SCAN_LIMIT = 4096  # characters of a text that are read at all

ID_RE = re.compile(r"al_[0-9]{1,18}")
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

#: A text of an alert: fixed, or made from the number of events the alert stands for.
Text = str | Callable[[int], str]

# -- cleaning -------------------------------------------------------------------------------------

_URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s'\"<>]+")
_PATH_START = r"(?:~/|\.{1,2}[/\\]|/|[A-Za-z]:[/\\]|\\\\)"
_QUOTED_PATH = re.compile(rf"(['\"]){_PATH_START}(?:(?!\1).)*\1")
_BARE_PATH = re.compile(
    rf"(?<![\w./\\\]-]){_PATH_START}(?=[^\s'\"/\\])[^\s'\",;()<>|]*",
)
_RELATIVE_PATH = re.compile(
    r"(?<![\w./\\-])(?:"
    r"(?:[\w.-]+[/\\]){2,}[\w.-]*"
    r"|[\w.-]+[/\\][\w.-]*\.[A-Za-z][A-Za-z0-9]{0,7}\b"
    r")"
)
_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+(?=\S*[0-9=+/])\S{8,}")
_ASSIGNED = re.compile(
    r"(?i)(?<![\w.-])[\w.-]*"
    r"(?:api[_-]?key|secret|password|passwd|pwd|passphrase|token|signature|authorization|cookie"
    r"|credential|private[_-]?key|otp)"
    r"[\w.-]*['\"]?\s*[=:]\s*"
    r"(?:\"[^\"]*\"|'[^']*'|(?:bearer|basic)\s+\S+|[^\s,;)}\]]+)"
)
_PREFIXED = re.compile(
    r"(?<![\w-])(?:sk-|sk_live_|sk_test_|xox[abprs]-|gh[opsu]_|github_pat_|AKIA|ASIA|AIza|eyJ)"
    r"[\w.+/=-]{6,}"
)
_OPAQUE = re.compile(r"[A-Za-z0-9+=]{32,}")
_URL_SAFE = re.compile(r"[A-Za-z0-9_+=-]{32,}")


def _redact_opaque(found: re.Match[str]) -> str:
    """A long run of letters and digits is a key; a long word or number is not."""
    text = found.group()
    mixed = any(c.isdigit() for c in text) and any(c.isalpha() for c in text)
    return "[redacted]" if mixed else text


def _redact_url_safe(found: re.Match[str]) -> str:
    """A token with ``_`` or ``-`` has digits and both cases; an alpha name has one case."""
    text = found.group()
    kinds = (str.isdigit, str.islower, str.isupper)
    return "[redacted]" if all(any(map(kind, text)) for kind in kinds) else text


def clean(text: str, limit: int) -> str:
    """One line of plain text without paths or secrets, cut to ``limit`` and ending in ``...``."""
    if len(text) > SCAN_LIMIT:  # drop the last word: half a key would not look like one
        head = text[:SCAN_LIMIT].rsplit(None, 1)
        text = f"{head[0] if len(head) == 2 else ''} ..."
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    text = _URL.sub("[url]", text)
    text = _QUOTED_PATH.sub(r"\1[path]\1", text)
    text = _BARE_PATH.sub("[path]", text)
    text = _RELATIVE_PATH.sub("[path]", text)
    for secret in (_BEARER, _ASSIGNED, _PREFIXED):
        text = secret.sub("[redacted]", text)
    text = _OPAQUE.sub(_redact_opaque, text)
    text = _URL_SAFE.sub(_redact_url_safe, text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value if math.isfinite(value) else None


def _details_json(kind: str, details: Mapping[str, Any]) -> str:
    """``details`` as a flat JSON object of text, numbers and nulls within ``DETAILS_LIMIT``."""
    flat: dict[str, Any] = {}
    for key, value in details.items():
        if value is None or isinstance(value, int | float):
            flat[key] = _number(value)
        else:
            short = REASON_LIMIT if kind == "live_halted" and key == "reason" else 500
            flat[key] = clean(str(value), short)
    while True:
        text = json.dumps(flat, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode("utf-8")) <= DETAILS_LIMIT:
            return text
        texts = [k for k, v in flat.items() if isinstance(v, str) and len(v) > 8]
        if not texts:
            raise ValueError(f"the details of a {kind} alert are over {DETAILS_LIMIT} bytes")
        longest = max(texts, key=lambda k: len(flat[k]))
        flat[longest] = flat[longest][: len(flat[longest]) // 2] + "..."


# -- the store ------------------------------------------------------------------------------------


class AlertNotFound(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """``alerts read`` names an id the store does not hold (Spec 30 section 14.7)."""

    def __init__(self, alert_id: str) -> None:
        super().__init__(f"no alert {alert_id}: it was deleted or replaced by a newer alert")
        self.details = {"id": alert_id}


def _seq(alert_id: str) -> int:
    if ID_RE.fullmatch(alert_id) is None:
        raise ConfigError(f"an alert id is al_ and digits, such as al_12, not {alert_id[:40]!r}.")
    return int(alert_id[3:])


def _item(row: sqlite3.Row) -> dict[str, Any]:
    """One row as the ``Alert`` object of section 14.3."""
    return {
        "id": f"al_{row['seq']}",
        "kind": row["kind"],
        "severity": row["severity"],
        "subject": row["subject"],
        "message": row["message"],
        "time": row["time"],
        "read": row["read_at"] is not None,
        "read_at": row["read_at"],
        "count": row["count"],
        "ref": row["ref"],
        "link": row["link"],
        "details": json.loads(row["details"]),
    }


def _by_severity(conn: sqlite3.Connection) -> dict[str, int]:
    """The unread alerts of the home by severity, each of the three named (0 when none)."""
    rows = conn.execute(
        "SELECT severity, COUNT(*) AS n FROM alerts WHERE read_at IS NULL GROUP BY severity"
    ).fetchall()
    found = {row["severity"]: int(row["n"]) for row in rows}
    return {severity: found.get(severity, 0) for severity in SEVERITIES}


def _counts(conn: sqlite3.Connection) -> dict[str, Any]:
    """``unread``, ``worst`` and ``newest`` of the whole home."""
    rows = conn.execute(
        "SELECT severity, COUNT(*) AS n FROM alerts WHERE read_at IS NULL GROUP BY severity"
    ).fetchall()
    unread = {row["severity"]: row["n"] for row in rows}
    newest = conn.execute("SELECT MAX(seq) FROM alerts").fetchone()[0]
    return {
        "unread": sum(unread.values()),
        "worst": next((s for s in reversed(SEVERITIES) if s in unread), None),
        "newest": None if newest is None else f"al_{newest}",
    }


def _asked_since(conn: sqlite3.Connection, account: str, signed_in_at: str | None) -> bool:
    """Whether the account already has a sign-in alert newer than its last sign-in (14.5)."""
    row = conn.execute(
        "SELECT time FROM alerts WHERE kind='needs_sign_in' AND object=? ORDER BY seq DESC",
        (account,),
    ).fetchone()
    if row is None:
        return False
    if not signed_in_at:
        return True
    return datetime.fromisoformat(row["time"]) > datetime.fromisoformat(signed_in_at)


def _raised_by(conn: sqlite3.Connection, kind: str, object: str, run: str) -> bool:
    """Whether the object's newest alert of ``kind`` came from the scheduled run ``run``."""
    row = conn.execute(
        "SELECT details FROM alerts WHERE kind=? AND object=? ORDER BY seq DESC", (kind, object)
    ).fetchone()
    return row is not None and json.loads(row["details"]).get("run") == run


def _retain(conn: sqlite3.Connection, now: datetime) -> None:
    """Retention, in the transaction of every insert (section 14.6)."""
    read_before = (now - timedelta(days=READ_DAYS)).strftime(TIME_FORMAT)
    all_before = (now - timedelta(days=MAX_DAYS)).strftime(TIME_FORMAT)
    conn.execute(
        "DELETE FROM alerts WHERE time < ? OR (read_at IS NOT NULL AND time < ?)",
        (all_before, read_before),
    )
    conn.execute(
        "DELETE FROM alerts WHERE seq NOT IN (SELECT seq FROM alerts ORDER BY seq DESC LIMIT ?)",
        (KEEP,),
    )


def _once_free(conn: sqlite3.Connection, statement: str) -> None:
    """Run ``statement``, trying again every ``BUSY_PAUSE_SECONDS`` while the file is busy, for
    up to ``BUSY_SECONDS``."""
    deadline = time.monotonic() + BUSY_SECONDS
    while True:
        try:
            conn.execute(statement)
            return
        except sqlite3.OperationalError as exc:
            # The low byte is the primary code of an extended one.
            busy = exc.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
            if not busy or time.monotonic() >= deadline:
                raise
        time.sleep(BUSY_PAUSE_SECONDS)


def _switch_to_wal(conn: sqlite3.Connection) -> None:
    """Put the file in WAL mode, waiting for other openers.

    SQLite fails this statement at once, without its busy handler, while another connection
    holds the write lock, as a second process's ``migrate`` does on a new file.
    """
    _once_free(conn, "PRAGMA journal_mode=WAL")


def _begin(conn: sqlite3.Connection, statement: str) -> None:
    """Begin a transaction, waiting for other writers in short, even steps.

    SQLite's own busy handler backs off to one look every 100 ms. While other processes write
    one after another, each for a moment, those looks keep missing the free moments until the
    time is up, and the alert would be lost.
    """
    conn.execute("PRAGMA busy_timeout=0")
    _once_free(conn, statement)
    conn.execute(f"PRAGMA busy_timeout={int(BUSY_SECONDS * 1000)}")


class AlertStore:
    """The alerts of one home's store file. Each call uses its own short-lived connection."""

    def __init__(self, path: Path, clock: Callable[[], datetime]) -> None:
        self._path = path
        self._clock = clock
        self._ready = False

    @contextmanager
    def _transaction(self, begin: str) -> Iterator[sqlite3.Connection]:
        refuse_alpha_code("the alerts")  # Spec 11 section 4.2: before any file is made
        if not self._ready:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            migrate(self._path)
            self._ready = True
        try:
            with closing(
                sqlite3.connect(self._path, timeout=BUSY_SECONDS, isolation_level=None)
            ) as conn:
                conn.row_factory = sqlite3.Row
                if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    _switch_to_wal(conn)
                _begin(conn, begin)
                try:
                    yield conn
                    conn.execute("COMMIT")
                finally:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
        except sqlite3.Error as exc:
            raise StoreError(f"database error: {exc}. Check the database file.") from exc

    def record(
        self,
        kind: str,
        severity: str,
        object: str,
        ref: str,
        link: str,
        subject: Text,
        message: Text,
        details: Mapping[str, Any],
        *,
        signed_in_at: str | None = None,
        run: str | None = None,
    ) -> str | None:
        """Record one event and return the new id. It never raises into its producer.

        An unread alert of the same ``kind`` and ``object`` is replaced: a new id, ``count`` one
        higher, the new event's texts. A text given as a function receives that count.
        ``run`` is the id of the scheduled run the event comes from: a run raises one alert, however
        often it tries, and the next run raises its own whatever the sign-in rule below says.
        ``signed_in_at`` is the account's last sign-in, read only for ``needs_sign_in``: none is
        raised while the account has one newer than it, or any when it is empty. ``None`` is
        returned then, and after a write that failed (logged).
        """
        try:
            if kind not in KINDS or severity not in SEVERITIES:
                raise ValueError(f"unknown alert kind or severity: {kind}, {severity}")
            now = self._clock().astimezone(UTC)
            mark = None if run is None else hashlib.sha256(run.encode()).hexdigest()[:16]
            stored = _details_json(kind, details if mark is None else {**details, "run": mark})
            with self._transaction("BEGIN IMMEDIATE") as conn:
                if mark is not None:
                    if _raised_by(conn, kind, object, mark):
                        return None
                elif kind == "needs_sign_in" and _asked_since(conn, object, signed_in_at):
                    return None
                old = conn.execute(
                    "SELECT count FROM alerts WHERE kind=? AND object=? AND read_at IS NULL "
                    "ORDER BY seq DESC",
                    (kind, object),
                ).fetchone()
                count = old["count"] + 1 if old else 1
                conn.execute(
                    "DELETE FROM alerts WHERE kind=? AND object=? AND read_at IS NULL",
                    (kind, object),
                )
                title = subject(count) if callable(subject) else subject
                body = message(count) if callable(message) else message
                inserted = conn.execute(
                    "INSERT INTO alerts (kind, severity, object, ref, link, subject, message, "
                    "details, count, time) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        kind,
                        severity,
                        object,
                        ref,
                        link,
                        clean(title, SUBJECT_LIMIT),
                        clean(body, MESSAGE_LIMIT),
                        stored,
                        count,
                        now.strftime(TIME_FORMAT),
                    ),
                )
                _retain(conn, now)
            return f"al_{inserted.lastrowid}"
        except Exception as exc:
            log.warning("the %s alert of %s was not written: %s", kind, object, exc)
            return None

    def list(
        self, *, unread: bool = False, limit: int = PAGE_DEFAULT, before: str | None = None
    ) -> dict[str, Any]:
        """``vt.alerts.list.v1``: newest first by the order of recording (section 14.7), with the
        unread counts by severity (``by_severity``, UX11-09) whatever the filter."""
        if not 0 <= limit <= PAGE_MAX:
            raise ConfigError(f"--limit is 0 to {PAGE_MAX}, not {limit}.")
        upper = None if before is None else _seq(before)
        with self._transaction("BEGIN") as conn:
            counts = _counts(conn)
            by_severity = _by_severity(conn)
            total = counts["unread"]
            if not unread:
                total = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
            rows = []
            if limit:
                rows = conn.execute(
                    "SELECT * FROM alerts WHERE (? = 0 OR read_at IS NULL) "
                    "AND (? IS NULL OR seq < ?) ORDER BY seq DESC LIMIT ?",
                    (int(unread), upper, upper, limit + 1),
                ).fetchall()
        items = [_item(row) for row in rows[:limit]]
        return {
            "unread": counts["unread"],
            "total": total,
            "worst": counts["worst"],
            "newest": counts["newest"],
            "by_severity": by_severity,
            "next": items[-1]["id"] if len(rows) > limit and items else None,
            "items": items,
        }

    def mark_read(self, alert_id: str, *, through: bool = False) -> dict[str, Any]:
        """``vt.alerts.read.v1``: mark one alert read, or it and every older unread one."""
        seq = _seq(alert_id)
        stamp = self._clock().astimezone(UTC).strftime(TIME_FORMAT)
        with self._transaction("BEGIN IMMEDIATE") as conn:
            if conn.execute("SELECT 1 FROM alerts WHERE seq=?", (seq,)).fetchone() is None:
                raise AlertNotFound(alert_id)
            marked = conn.execute(
                "UPDATE alerts SET read_at=? WHERE read_at IS NULL "
                "AND (seq = ? OR (? = 1 AND seq < ?))",
                (stamp, seq, int(through), seq),
            ).rowcount
            counts = _counts(conn)
        return {"marked": marked, **counts}


# -- the producers' words -------------------------------------------------------------------------

#: Run kind -> how a subject and a message name it.
_RUN_WORDS = {
    "backtest": ("Backtest", "a backtest"),
    "optimization": ("Optimization", "an optimization"),
    "compare": ("Comparison", "a comparison"),
}

#: Run kinds whose end raises nothing: the phone reads no strategy fit (Spec 30 section 14.2).
_QUIET_KINDS = frozenset({"strategy_fit", "strategy_holdout"})


def _duration(milliseconds: int) -> str:
    seconds = max(0, round(milliseconds / 1000))
    if seconds < 60:
        return f"{seconds} s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"


def run_ended(
    alerts: AlertStore,
    run_id: str,
    state: str,
    *,
    run_kind: str,
    alpha: str | None,
    dataset: str | None,
    duration_ms: int,
    metrics: Mapping[str, Any] | None,
    error: str | None,
) -> None:
    """``run_finished`` or ``run_failed`` for a run that ended; a cancelled one raises nothing,
    and nothing is raised for a strategy fit, a holdout look or the runs of ``examples
    generate`` (``VT_EXAMPLES_RUN=1``)."""
    if state not in ("succeeded", "failed") or run_kind in _QUIET_KINDS:
        return
    if os.environ.get("VT_EXAMPLES_RUN") == "1":
        return
    kind = "optimization" if run_kind == "optimize" else run_kind
    title, one = _RUN_WORDS.get(kind, ("Run", "a run"))
    name = alpha or run_id
    on = f" on {dataset}" if dataset else ""
    took = _duration(duration_ms)
    total_return = _number((metrics or {}).get("total_return"))
    sharpe = _number((metrics or {}).get("sharpe_ratio"))
    done = state == "succeeded"
    word = "finished" if done else "failed"
    if done:
        facts = []
        if total_return is not None:
            facts.append(f"total return {total_return * 100:+.2f}%")
        if sharpe is not None:
            facts.append(f"Sharpe {sharpe:.2f}")
        result = f"{took}: {', '.join(facts)}." if facts else f"{took}."
        first = f"{one.capitalize()}{on} took {result}"
        newest = f"The newest, {one}{on}, took {result}"
    else:
        why = clean(error or "no error text", MESSAGE_LIMIT).rstrip(".")
        first = f"After {took}: {why}."
        newest = f"The newest, {one}{on}, failed after {took}: {why}."
    alerts.record(
        "run_finished" if done else "run_failed",
        "info" if done else "warning",
        name,
        run_id,
        f"/research/runs/{run_id}",
        lambda count: (
            f"{title} of {name} {word}" if count == 1 else f"{count} runs of {name} {word}"
        ),
        lambda count: first if count == 1 else newest,
        {
            "run_kind": kind,
            "alpha": alpha,
            "dataset": dataset,
            "duration_ms": duration_ms,
            "total_return": total_return,
            "sharpe_ratio": sharpe,
            "error": error,
        },
    )


#: Why a paper session ended -> the severity of its alert.
_STOP_SEVERITY = {
    "stopped": "info",
    "data_end": "info",
    "cancelled": "warning",
    "error": "critical",
}


def paper_stopped(
    alerts: AlertStore,
    *,
    session: str,
    alpha: str,
    reason: str,
    by: str | None,
    error: str | None,
    equity: float | None,
    bars: int,
) -> None:
    """``paper_stopped``: ``reason`` is ``stopped``, ``data_end``, ``cancelled`` or ``error``."""
    amount = _number(equity)
    after = f"after {bars} bars" + ("" if amount is None else f"; equity {amount:.2f}")
    if reason == "error":
        why = clean(error or "no error text", 160).rstrip(".")
        message = f"The paper loop ended on an error: {why}. Start the session again on the PC."
    elif reason == "cancelled":
        message = f"Its command was cancelled {after}."
    elif reason == "data_end":
        message = f"Its feed ran out of bars {after}."
    else:
        message = f"Stopped by its controls ({by}) {after}."
    ending = " on an error" if reason == "error" else ""
    alerts.record(
        "paper_stopped",
        _STOP_SEVERITY[reason],
        session,
        session,
        "/research/runs?kind=paper",
        f"Paper session {session} stopped{ending}",
        message,
        {
            "session": session,
            "alpha": alpha,
            "reason": reason,
            "by": by,
            "error": error,
            "equity": amount,
            "bars": bars,
        },
    )


def paper_paused(
    alerts: AlertStore, *, session: str, alpha: str, errors: int, last_error: str
) -> None:
    """``paper_paused``: the engine paused the session after ``errors`` alpha errors in a row."""
    why = clean(last_error, 160).rstrip(".")
    alerts.record(
        "paper_paused",
        "warning",
        session,
        session,
        "/research/runs?kind=paper",
        f"Paper session {session} paused itself",
        f"{errors} alpha errors in a row; the last: {why}. The session waits, paused.",
        {"session": session, "alpha": alpha, "errors": errors, "last_error": last_error},
    )
