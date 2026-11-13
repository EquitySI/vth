"""Simulation Snapshots Storage Engine (alpha-dev SQLite / PostgreSQL compatible)."""

import sqlite3
import hashlib
import json
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path


DEFAULT_DB_PATH = "alpha.sqlite3"


def compute_hash(data: Any) -> str:
    """Compute deterministic SHA-256 hash."""
    canonical = json.dumps(data, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class SnapshotStore:
    """Manages SQLite storage for immutable simulation runs and parameter snapshots."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            # 1. Master Run Record
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                alpha_name TEXT NOT NULL,
                profile TEXT NOT NULL,
                objective TEXT NOT NULL,
                combinations INTEGER NOT NULL,
                best_params_hash TEXT,
                source_sha TEXT NOT NULL,
                initial_cash REAL NOT NULL,
                config_json TEXT NOT NULL
            );
            """)

            # 2. Individual Parameter Step Snapshots
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS run_steps (
                run_id TEXT NOT NULL REFERENCES runs(id),
                idx INTEGER NOT NULL,
                params_hash TEXT NOT NULL,
                params_json TEXT NOT NULL,
                error TEXT,
                eligible INTEGER DEFAULT 1,
                rank INTEGER,
                seconds REAL NOT NULL,
                sharpe_ratio REAL,
                cagr REAL,
                sortino_ratio REAL,
                max_drawdown REAL,
                win_rate REAL,
                profit_factor REAL,
                trades INTEGER,
                turnover REAL,
                fee_rate REAL,
                PRIMARY KEY (run_id, params_hash)
            );
            """)

            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_runs_alpha ON runs(alpha_name, created_at);"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_steps_sharpe ON run_steps(sharpe_ratio DESC);"
            )
            conn.commit()

    def save_run(
        self,
        run_id: str,
        alpha_name: str,
        profile: str,
        objective: str,
        combinations: int,
        source_sha: str,
        initial_cash: float,
        config: Dict[str, Any],
    ):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO runs (
                    id, created_at, alpha_name, profile, objective, combinations,
                    best_params_hash, source_sha, initial_cash, config_json
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    run_id,
                    datetime.now(timezone.utc).isoformat(),
                    alpha_name,
                    profile,
                    objective,
                    combinations,
                    source_sha,
                    initial_cash,
                    json.dumps(config),
                ),
            )
            conn.commit()

    def save_step(
        self,
        run_id: str,
        idx: int,
        params: Dict[str, Any],
        metrics: Optional[Dict[str, float]],
        seconds: float,
        error: Optional[str] = None,
        eligible: int = 1,
    ) -> str:
        params_hash = compute_hash(params)
        params_json = json.dumps(params, sort_keys=True)

        m = metrics or {}
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO run_steps (
                    run_id, idx, params_hash, params_json, error, eligible, rank,
                    seconds, sharpe_ratio, cagr, sortino_ratio, max_drawdown,
                    win_rate, profit_factor, trades, turnover, fee_rate
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    idx,
                    params_hash,
                    params_json,
                    error,
                    eligible,
                    seconds,
                    m.get("sharpe_ratio"),
                    m.get("cagr"),
                    m.get("sortino_ratio"),
                    m.get("max_drawdown"),
                    m.get("win_rate"),
                    m.get("profit_factor"),
                    int(m.get("trades", 0)),
                    m.get("turnover"),
                    m.get("fee_rate", 0.0),
                ),
            )
            conn.commit()
        return params_hash

    def update_ranks_and_best(self, run_id: str, objective: str = "sharpe_ratio"):
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"""
                SELECT params_hash FROM run_steps
                WHERE run_id = ? AND error IS NULL
                ORDER BY {objective} DESC
                """,
                (run_id,),
            )
            rows = cursor.fetchall()
            best_hash = rows[0]["params_hash"] if rows else None

            for rank_idx, row in enumerate(rows, start=1):
                cursor.execute(
                    "UPDATE run_steps SET rank = ? WHERE run_id = ? AND params_hash = ?",
                    (rank_idx, run_id, row["params_hash"]),
                )

            if best_hash:
                cursor.execute(
                    "UPDATE runs SET best_params_hash = ? WHERE id = ?",
                    (best_hash, run_id),
                )
            conn.commit()

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM runs WHERE id = ? OR id LIKE ?", (run_id, f"{run_id}%"))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_top_steps(
        self, run_id: str, top: int = 10, objective: str = "sharpe_ratio"
    ) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                f"""
                SELECT * FROM run_steps
                WHERE (run_id = ? OR run_id LIKE ?) AND error IS NULL
                ORDER BY {objective} DESC
                LIMIT ?
                """,
                (run_id, f"{run_id}%", top),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_run_steps(
        self,
        run_id: str,
        limit: int = 20,
        offset: int = 0,
        objective: str = "sharpe_ratio",
        min_trades: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Query steps of a run with sorting, filtering, and pagination."""
        query = "SELECT * FROM run_steps WHERE (run_id = ? OR run_id LIKE ?) AND error IS NULL"
        params: List[Any] = [run_id, f"{run_id}%"]

        if min_trades is not None:
            query += " AND trades >= ?"
            params.append(min_trades)

        query += f" ORDER BY {objective} DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def count_run_steps(self, run_id: str, min_trades: Optional[int] = None) -> int:
        query = (
            "SELECT COUNT(*) FROM run_steps WHERE (run_id = ? OR run_id LIKE ?) AND error IS NULL"
        )
        params: List[Any] = [run_id, f"{run_id}%"]
        if min_trades is not None:
            query += " AND trades >= ?"
            params.append(min_trades)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return cursor.fetchone()[0]

    def list_runs(
        self,
        alpha_name: Optional[str] = None,
        profile: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Query historical runs with filtering and pagination."""
        conditions = []
        params: List[Any] = []

        if alpha_name:
            conditions.append("alpha_name LIKE ?")
            params.append(f"%{alpha_name}%")
        if profile:
            conditions.append("profile LIKE ?")
            params.append(f"%{profile}%")

        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT * FROM runs {where_clause} ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def count_runs(
        self,
        alpha_name: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> int:
        """Count total historical runs matching filter criteria."""
        conditions = []
        params: List[Any] = []

        if alpha_name:
            conditions.append("alpha_name LIKE ?")
            params.append(f"%{alpha_name}%")
        if profile:
            conditions.append("profile LIKE ?")
            params.append(f"%{profile}%")

        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"SELECT COUNT(*) FROM runs {where_clause}"

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return cursor.fetchone()[0]
