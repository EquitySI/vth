"""Records runs of the real ``ConnectorService.submit`` for the TLA+ model (``proofs/tla/SendRun.tla``),
one event per line: ``PYTHONPATH=tests:. python3 -m logic.send_record <dir>``.

Each run has two processes on one home. Where a process dies it is killed with SIGKILL, and a new one
finds only what is on disk. A power cut kills both and takes what was not synced."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path

from logic.send_world import STEPS, Event, World, steps

Story = Callable[[World], None]
#: The moments of a submit that is sent: before each step, and the second look at the halt file.
MOMENTS = [f"{step}_again" if step in STEPS[:n] else step for n, step in enumerate(STEPS)]
IDS, PROCESSES = 4, 2


class Over(Exception):
    """A rule is broken or a step is missing: the run ends here, and the model refuses it."""


def ask(world: World, process: int, number: int, *, other: bool = False) -> None:
    if world.wrong or world.of(process).at is not None:
        raise Over
    world.ask(process, number, other=other)


def to(world: World, process: int, moment: str) -> None:
    """The process goes on until it stands at the moment."""
    for step in MOMENTS[: MOMENTS.index(moment) + 1]:
        if world.of(process).at != step.removesuffix("_again"):
            raise Over
        if step != moment:
            world.go(process)


def send(world: World, process: int, number: int, answer: str = "acked") -> None:
    ask(world, process, number)
    world.finish(process, answer)


def after(world: World) -> None:
    """The same order comes again from each process, then a new one."""
    if world.torn:
        send(world, 2, 1)
        world.repair()
    send(world, 1, 1)
    send(world, 2, 1)
    send(world, 2, 4)


def calm(world: World) -> None:
    send(world, 1, 1)
    send(world, 1, 2)
    after(world)


def dies(world: World, *, moment: str, cut: bool = False) -> None:
    ask(world, 1, 1)
    to(world, 1, moment)
    world.kill(1, cut=cut)
    after(world)


def loses_power(world: World, *, moment: str, half: bool = False) -> None:
    send(world, 2, 2)
    ask(world, 1, 1)
    to(world, 1, moment)
    world.power(lost=True, half=half)
    send(world, 2, 2)
    after(world)


def halted(world: World, *, moment: str) -> None:
    """The account is halted while an order of the first process is on its way."""
    ask(world, 1, 1)
    to(world, 1, moment)
    world.halt()
    world.finish(1)
    send(world, 2, 2)
    world.resume()
    send(world, 2, 2)
    after(world)


def two_at_once(world: World, *, second: int) -> None:
    """The second process waits at the lock while the first one is in the middle of its send."""
    ask(world, 1, 1)
    ask(world, 2, second)
    to(world, 1, "submit")
    world.go(2)
    world.finish(1)
    world.finish(2)
    after(world)


def waits_too_long(world: World) -> None:
    ask(world, 1, 1)
    world.go(1)
    ask(world, 2, 2)
    world.wait(31)
    world.go(2)  # the lock is taken still
    world.finish(2)
    ask(world, 2, 3)
    world.wait(31)
    world.finish(1)
    world.finish(2)  # the lock is free, and it is too late
    send(world, 2, 3)
    after(world)


def dies_twice(world: World) -> None:
    """Nobody has synced the folder when the second process sends; then the power goes."""
    ask(world, 1, 1)
    to(world, 1, "folder")
    world.kill(1)
    send(world, 2, 2)
    world.power(lost=True, half=False)
    send(world, 2, 2)
    after(world)


def disk_full(world: World, *, step: str) -> None:
    ask(world, 1, 1)
    to(world, 1, step)
    world.go(1, fails=True)
    world.finish(1)
    after(world)


def venue(world: World, *, answer: str) -> None:
    send(world, 1, 1, answer)
    after(world)


def other_order(world: World) -> None:
    send(world, 1, 1)
    ask(world, 2, 1, other=True)
    world.finish(2)
    after(world)


def journal_deleted(world: World) -> None:
    send(world, 1, 1)
    world.delete()
    send(world, 2, 1)
    send(world, 2, 2)
    world.restore()
    send(world, 2, 2)
    after(world)


STORIES: dict[str, Story] = {
    "calm": calm,
    **{f"dies_before_{moment}": partial(dies, moment=moment) for moment in MOMENTS},
    "dies_in_the_line": partial(dies, moment="line", cut=True),
    "dies_twice": dies_twice,
    **{
        f"loses_power_before_{moment}": partial(loses_power, moment=moment)
        for moment in MOMENTS[MOMENTS.index("sync") :]
    },
    "loses_power_in_the_line": partial(loses_power, moment="sync", half=True),
    **{f"halted_before_{moment}": partial(halted, moment=moment) for moment in MOMENTS},
    "two_at_once": partial(two_at_once, second=2),
    "same_order_twice_at_once": partial(two_at_once, second=1),
    "waits_too_long": waits_too_long,
    "file_not_synced": partial(disk_full, step="sync"),
    "folder_not_synced": partial(disk_full, step="folder"),
    "venue_refuses": partial(venue, answer="refused"),
    "venue_is_silent": partial(venue, answer="timed out"),
    "other_order": other_order,
    "journal_deleted": journal_deleted,
}


def play(world: World, name: str) -> list[Event]:
    """The events of one run, from an account that never sent an order."""
    world.reset()
    with suppress(Over):
        STORIES[name](world)
    events = list(world.events)
    world.power(lost=False, half=False)  # nobody has an order when the next run begins
    return [{"event": "world", "ids": IDS, "processes": PROCESSES}, *events]


def record() -> dict[str, list[Event]]:
    """The events of every run, the same each time."""
    with steps():
        world = World(PROCESSES, killed=True)
        try:
            return {name: play(world, name) for name in STORIES}
        finally:
            world.close()


def same_order_and_a_death(moment: str) -> Event:
    """Both processes submit ``p-0001`` to the core's fake venue, which keeps its book on disk. The
    first one is killed before the step, comes back and asks again; then a new order follows."""
    with steps():
        world = World(PROCESSES, killed=True, booked=True)
        try:
            ask(world, 1, 1)
            ask(world, 2, 1)
            to(world, 1, moment)
            world.kill(1)
            world.finish(2)
            send(world, 1, 1)
            said = [event["said"] for event in world.events if event["event"] == "told"]
            first = world.requests
            send(world, 2, 2)
            return {"said": said, "requests": first, "then": world.requests, "wrong": world.wrong}
        except Over:
            return {"wrong": [*world.wrong, "a step is missing"]}
        finally:
            world.close()


def main(folder: Path) -> None:
    for name, events in record().items():
        lines = "".join(json.dumps(event) + "\n" for event in events)
        (folder / f"{name}.ndjson").write_text(lines, encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "--deaths":
        sys.stdout.write(json.dumps({moment: same_order_and_a_death(moment) for moment in MOMENTS}))
    else:
        main(Path(sys.argv[1]))
