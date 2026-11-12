"""State persistence for paper trading positions and order history."""

from pathlib import Path

__all__ = ["PaperState"]


class PaperState:
    """Persistent storage for paper trading session states and active orders."""

    def __init__(self, db_path: str | Path = "paper.sqlite3") -> None:
        self.db_path = Path(db_path)

    def save(self) -> None:
        """Persist current session state to database."""
        raise NotImplementedError("PaperState.save is not yet implemented")

    def load(self) -> None:
        """Load session state from database."""
        raise NotImplementedError("PaperState.load is not yet implemented")
