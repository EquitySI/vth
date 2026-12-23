"""``@every(cases)`` runs a test on ``LOGIC_CASES`` drawn cases: 1,000 in ``make check``, 100,000 when
the logic gate asks.

Hypothesis spends about a millisecond on each example it makes and far less on a value inside it, so
an example is a list of 25 cases. A failure still names the one case that fails. The phase
``explain`` is left out: it changes the smallest failing example hundreds of times, which takes
minutes here, and the message of a rule already says what was expected.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Sequence
from typing import TypeVar

import pytest
from hypothesis import Phase, example, given, settings
from hypothesis import strategies as st

T = TypeVar("T")

CASES = int(os.environ.get("LOGIC_CASES", "1000"))
AT_ONCE = 25
PHASES = (Phase.explicit, Phase.generate, Phase.shrink)


def known_broken(link: str) -> pytest.MarkDecorator:
    """Marks the test of a rule the code is known to break: an ordinary run skips it and names the
    link, the gate (it sets ``LOGIC_CASES``) runs it. The rule in ``logic.json`` has the same link."""
    return pytest.mark.skipif("LOGIC_CASES" not in os.environ, reason=f"known broken: {link}")


class Drawn:
    """The draws of ``random.Random`` that a case needs, read from the bytes of one example. Hypothesis
    makes a failing case smaller by making the bytes smaller: an earlier choice, a lower number."""

    def __init__(self, data: bytes) -> None:
        self._left = int.from_bytes(data, "little")

    def randint(self, a: int, b: int) -> int:
        self._left, number = divmod(self._left, b - a + 1)
        return a + number

    def choice(self, seq: Sequence[T]) -> T:
        return seq[self.randint(0, len(seq) - 1)]


def drawn(case: Callable[[Drawn], T], size: int = 64) -> st.SearchStrategy[T]:
    """Cases of the generator ``case``, from ``size`` drawn bytes each."""
    return st.binary(min_size=size, max_size=size).map(lambda data: case(Drawn(data)))


def every(cases: st.SearchStrategy[T], *fixed: T) -> Callable[[Callable[[T], None]], Callable]:
    """``cases`` draws the one argument of the test; ``fixed`` are cases that always run."""

    def decorate(test: Callable[[T], None]) -> Callable:
        def run(drawn: list[T]) -> None:
            for case in drawn:
                test(case)

        run.__name__, run.__doc__ = test.__name__, test.__doc__
        run.__module__ = test.__module__
        run = given(st.lists(cases, min_size=AT_ONCE, max_size=AT_ONCE))(run)
        for case in fixed:
            run = example([case])(run)
        return settings(
            max_examples=math.ceil(CASES / AT_ONCE), deadline=None, database=None, phases=PHASES
        )(run)

    return decorate
