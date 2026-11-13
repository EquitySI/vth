"""SQLite snapshot storage for backtest and optimization runs."""

from pathlib import Path

__all__ = ["SnapshotStore"]


class SnapshotStore:
    """Persistent SQLite storage for strategy simulation runs, artifacts, and metrics."""

    def __init__(self, db_path: str | Path = "alpha.sqlite3") -> None:
        self.db_path = Path(db_path)

    def save_run(self, run_data: dict[str, object]) -> str:
        """Persist a simulation run and return its unique run ID."""
        raise NotImplementedError("SnapshotStore.save_run is not yet implemented")

    def get_run(self, run_id: str) -> dict[str, object]:
        """Retrieve stored metadata, parameters, and metrics for a run ID."""
        raise NotImplementedError("SnapshotStore.get_run is not yet implemented")

    def list_runs(self, limit: int = 100) -> list[dict[str, object]]:
        """List historical simulation runs ordered by execution timestamp."""
        raise NotImplementedError("SnapshotStore.list_runs is not yet implemented")
