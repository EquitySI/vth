"""A non-deterministic child id source: imports random."""

import random

from xp_good import HalvesAlgo


class Shuffled(HalvesAlgo):
    name = "xp-random"
    salt = random.random()  # noqa: S311
