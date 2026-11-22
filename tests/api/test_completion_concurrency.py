"""Concurrent completion calls must share Jedi's single subprocess safely (issue #77)."""

from __future__ import annotations

import pathlib
import threading
import time

from vector_trading.services import completion
from vector_trading.services.settings import load_settings

SOURCE = "import vector_trading\nvector_trading."
LINE = 2
COLUMN = 15
ROUNDS = 20
DEADLINE_S = 5.0


def test_two_threads_complete_at_once_without_stalling(home: pathlib.Path) -> None:
    settings = load_settings({"VT_HOME": str(home)})

    def ask(results: list[dict[str, object]], errors: list[Exception]) -> None:
        try:
            results.append(completion.complete(settings, SOURCE, LINE, COLUMN))
        except Exception as error:
            errors.append(error)

    for round_number in range(1, ROUNDS + 1):
        results: list[dict[str, object]] = []
        errors: list[Exception] = []

        threads = [
            threading.Thread(target=ask, args=(results, errors), daemon=True) for _ in range(2)
        ]
        started = time.monotonic()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=DEADLINE_S)
        elapsed = time.monotonic() - started
        stalled = [thread for thread in threads if thread.is_alive()]
        assert not stalled, f"round {round_number} stalled for {elapsed:.1f} s"
        assert not errors, f"round {round_number} raised: {errors[0]!r}"
        assert len(results) == 2
        assert all(result["items"] for result in results)
