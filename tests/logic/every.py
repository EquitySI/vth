"""``@every(cases)`` runs a test on ``LOGIC_CASES`` drawn cases: 1,000 in ``make check``, 100,000 when
the logic gate asks.

Hypothesis spends about a millisecond on each example it makes and far less on a value inside it, so
an example is a list of 25 cases. A failure still names the one case that fails. The phase
``explain`` is left out: it changes the smallest failing example hundreds of times, which takes
minutes here, and the message of a rule already says what was expected.

``@every(cases, *fixed, parts=2)`` splits a long test, so that two workers share its cases. The parts
draw from seeds of their own, so together they are as many cases as the whole test. The fixed cases run
between the parts, too: a pytest-xdist worker holds the test it runs and the next one, and two parts in
a row would wait for each other. A part says "passed" only in a run that has all the others: without
one it is skipped, and the gate then calls the rule not proved. A part that fails names the command that
repeats it.
"""

from __future__ import annotations

import math
import os
import secrets
from collections.abc import Callable, Sequence
from typing import TypeVar

import pytest
from hypothesis import Phase, example, given, seed, settings
from hypothesis import strategies as st

T = TypeVar("T")

CASES = int(os.environ.get("LOGIC_CASES", "1000"))
AT_ONCE = 25
PHASES = (Phase.explicit, Phase.generate, Phase.shrink)
#: The parts of a test draw from it: a new one for each run, unless a failure is repeated.
SEED = os.environ.get("LOGIC_SEED") or str(secrets.randbits(64))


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


def every(
    cases: st.SearchStrategy[T], *fixed: T, parts: int = 1
) -> Callable[[Callable[[T], None]], Callable]:
    """``cases`` draws the one argument of the test; ``fixed`` are cases that always run."""

    def decorate(test: Callable[[T], None]) -> Callable:
        if parts == 1:
            return examples_of(test, cases, fixed, math.ceil(CASES / AT_ONCE))
        return in_parts(test, parts_of(test, cases, fixed, parts))

    return decorate


def examples_of(
    test: Callable[[T], None],
    cases: st.SearchStrategy[T],
    fixed: Sequence[T],
    count: int,
    phases: Sequence[Phase] = PHASES,
) -> Callable[[], None]:
    """The test on ``count`` drawn examples and on each fixed case."""

    def run(drawn: list[T]) -> None:
        for case in drawn:
            test(case)

    run.__name__, run.__doc__ = test.__name__, test.__doc__
    run.__module__ = test.__module__
    run = given(st.lists(cases, min_size=AT_ONCE, max_size=AT_ONCE))(run)
    for case in fixed:
        run = example([case])(run)
    return settings(max_examples=count, deadline=None, database=None, phases=phases)(run)


def parts_of(
    test: Callable[[T], None], cases: st.SearchStrategy[T], fixed: Sequence[T], parts: int
) -> dict[str, Callable[[], None]]:
    """The parts of a test by name, in the order in which they run."""
    share = math.ceil(CASES / AT_ONCE / parts)
    runs = {}
    for part in range(1, parts + 1):
        name = f"part-{part}-of-{parts}"
        # Each part begins with the simplest example, so only the first one counts it.
        run = examples_of(test, cases, fixed, share + (part > 1))
        runs[name] = seed(f"{SEED} {test.__name__} {name}")(run)
        if part < parts:
            runs[f"fixed-cases-{part}"] = examples_of(test, cases, fixed, 1, (Phase.explicit,))
    return runs


def in_parts(test: Callable[[T], None], runs: dict[str, Callable[[], None]]) -> Callable:
    """One pytest test for each of ``runs``. None of them passes in a run without the others."""

    @pytest.mark.parametrize("part", runs)
    def run(request: pytest.FixtureRequest, part: str) -> None:
        name = request.node.nodeid
        try:
            runs[part]()
        except Exception as error:
            error.add_note(
                f"Repeat it: LOGIC_SEED={SEED} LOGIC_CASES={CASES} "
                f"pytest -o faulthandler_timeout=0 '{name}'"
            )
            raise
        there = {item.nodeid for item in request.session.items}
        missing = [other for other in runs if name.replace(f"[{part}]", f"[{other}]") not in there]
        if missing:
            pytest.skip(f"{part} holds, but {', '.join(missing)} did not run: nothing is shown")

    run.__name__, run.__doc__, run.__module__ = test.__name__, test.__doc__, test.__module__
    return run
