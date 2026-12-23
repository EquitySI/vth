"""The logic check of an extension package (Spec 43 section 5): the package's own code answers
generated cases in a child process, and the core judges the answers with its own rules.

    python -m vector_trading.extensions.logic --type execution --entry <folder>

``execution`` holds the rules of an execution algorithm and ``cases`` draws the parents. ``process``
starts ``child``, the program the package runs in; ``wire`` holds the JSON lines between the two and
``report`` the result.
"""

from __future__ import annotations
