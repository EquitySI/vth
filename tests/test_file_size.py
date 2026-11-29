"""The Python files of the package stay at 600 lines or fewer (Spec 19 section 2).

The files that were over the limit on 2026-11-29 are listed as known exceptions; any other file of
``vector_trading/`` over 600 lines fails.
"""

from __future__ import annotations

from pathlib import Path

LIMIT = 600
PACKAGE = Path(__file__).resolve().parents[1] / "vector_trading"

KNOWN_EXCEPTIONS: frozenset[str] = frozenset(
    {
        "cli/commands/backtests.py",
        "cli/commands/bots.py",
        "cli/commands/chat.py",
        "cli/commands/connectors.py",
        "cli/commands/data.py",
        "cli/commands/schedules.py",
        "cli/runner.py",
        "connectors/contract.py",
        "connectors/credentials.py",
        "connectors/fake.py",
        "connectors/models.py",
        "connectors/service.py",
        "connectors/venues/binance/base.py",
        "connectors/venues/dnse/base.py",
        "connectors/venues/dnse/testing.py",
        "connectors/venues/dnse/wire.py",
        "connectors/venues/okx/base.py",
        "connectors/venues/okx/testing.py",
        "connectors/venues/okx/wire.py",
        "server/schemas.py",
        "services/bots/content.py",
        "services/bots/schedule_model.py",
        "services/bots/schedule_runner.py",
        "services/bots/schedule_store.py",
        "services/bots/scopes.py",
        "services/bots/store.py",
        "services/chat/drivers/codex.py",
        "services/downloads.py",
        "services/execution/runtime.py",
        "services/optimize.py",
        "services/paper.py",
    }
)


def oversized(package: Path) -> list[str]:
    """The ``.py`` files under ``package`` with more than ``LIMIT`` lines, as POSIX paths."""
    found = []
    for path in sorted(package.rglob("*.py")):
        if len(path.read_bytes().splitlines()) > LIMIT:
            found.append(path.relative_to(package).as_posix())
    return found


def test_a_file_over_the_limit_is_found(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "big.py").write_text("x = 1\n" * (LIMIT + 1))
    (tmp_path / "at_limit.py").write_text("x = 1\n" * LIMIT)

    assert oversized(tmp_path) == ["sub/big.py"]


def test_no_unlisted_package_file_is_over_the_limit() -> None:
    new = [name for name in oversized(PACKAGE) if name not in KNOWN_EXCEPTIONS]

    assert not new, (
        f"over {LIMIT} lines: {new}. Split the file (Spec 19 section 2); the known exceptions "
        "in tests/test_file_size.py are only the files that were over the limit on 2026-11-29."
    )
