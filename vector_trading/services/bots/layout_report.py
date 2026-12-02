"""The report types of the layout migration and its rollback (``vt.bots.migrate.v1``)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

__all__ = ["BotMigration", "MigrationReport", "Status", "Step"]

Status = Literal["done", "skipped", "conflict"]


@dataclass(frozen=True)
class Step:
    """The result of one migration step of one bot."""

    step: str
    status: Status
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        """Return the ``steps`` item of ``vt.bots.migrate.v1``."""
        return {"step": self.step, "status": self.status, "detail": self.detail}


@dataclass(frozen=True)
class BotMigration:
    """The steps of one bot."""

    id: str
    steps: tuple[Step, ...]

    def as_dict(self) -> dict[str, object]:
        """Return the ``bots`` item of ``vt.bots.migrate.v1``."""
        return {"id": self.id, "steps": [step.as_dict() for step in self.steps]}


@dataclass(frozen=True)
class MigrationReport:
    """What :func:`migrate_home` did, or would do with ``dry_run``."""

    from_layout: int
    to_layout: int
    dry_run: bool
    bots: tuple[BotMigration, ...] = ()
    #: ``(bot id, message)`` of every bot whose migration raised; ``.layout`` is not written then.
    failed: tuple[tuple[str, str], ...] = ()

    @property
    def conflicts(self) -> int:
        """The number of steps that left something in place for the person to settle."""
        return sum(1 for bot in self.bots for step in bot.steps if step.status == "conflict")

    def as_dict(self) -> dict[str, object]:
        """Return the data of ``vt.bots.migrate.v1``."""
        return {
            "from": self.from_layout,
            "to": self.to_layout,
            "dry_run": self.dry_run,
            "bots": [bot.as_dict() for bot in self.bots],
            "conflicts": self.conflicts,
        }
