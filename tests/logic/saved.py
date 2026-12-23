"""What the logic gate's ``save`` wrote: shared cases with the answers of the proved model. The test
compares the real code with them, without Lean."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

FOLDER = Path(__file__).parent / "saved"
ADVICE = (
    "A bug: fix the code. Changed on purpose: change the rule and the model, then run "
    "`logic_gate.py save`."
)


def answers(name: str) -> Iterator[tuple[dict, dict]]:
    """The cases of one file, each with the answer of the proved model."""
    for line in (FOLDER / f"{name}.jsonl").read_text("utf-8").splitlines():
        yield from json.loads(line)
