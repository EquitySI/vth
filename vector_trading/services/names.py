"""Readable random names for new alphas: ``amber_falcon``, ``quiet_harbor``."""

from __future__ import annotations

import random

ADJECTIVES = (
    "amber", "bold", "brisk", "calm", "clever", "crisp", "daring", "dusty", "eager", "fancy",
    "gentle", "golden", "hazy", "humble", "icy", "ivory", "jolly", "keen", "lively", "lucid",
    "mellow", "mighty", "nimble", "noble", "olive", "plucky", "proud", "quiet", "rapid",
    "rustic", "silent", "sunny", "swift", "tidy", "umber", "vivid", "wild", "witty", "young",
    "zesty",
)  # fmt: skip
NOUNS = (
    "anchor", "badger", "beacon", "canyon", "cedar", "comet", "delta", "dolphin", "eagle",
    "ember", "falcon", "forest", "fox", "garden", "glacier", "harbor", "heron", "horizon",
    "island", "jaguar", "koala", "lagoon", "lynx", "maple", "meadow", "mesa", "narwhal",
    "nebula", "oasis", "orchid", "otter", "panda", "quartz", "raven", "sparrow", "tiger",
    "valley", "walrus", "yak", "zebra",
)  # fmt: skip


def readable_name(taken: set[str], rng: random.Random | None = None) -> str:
    """An ``adjective_noun`` name that is not in ``taken`` (a number is added if every pair is)."""
    pick = rng or random.Random()  # noqa: S311 - a label, not a secret
    for _ in range(200):
        name = f"{pick.choice(ADJECTIVES)}_{pick.choice(NOUNS)}"
        if name not in taken:
            return name
    base = f"{pick.choice(ADJECTIVES)}_{pick.choice(NOUNS)}"
    number = 2
    while f"{base}_{number}" in taken:
        number += 1
    return f"{base}_{number}"
