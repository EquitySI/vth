"""Execution profiles (Spec 44): the file that says how an order is worked, its versions on this
computer and the sentence of each of its rules.

``read`` turns the text of a file into the typed ``model.ExecutionProfile`` or refuses it,
``store`` keeps every version unchanged under ``<home>/execution-profiles`` and ``words`` says each
rule in one sentence. Nothing here plans or sends an order.
"""

from __future__ import annotations

__all__: list[str] = []
