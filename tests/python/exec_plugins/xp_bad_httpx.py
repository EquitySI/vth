"""Imports httpx: refused by lint_algo before the module runs."""

import httpx  # noqa: F401
from xp_good import HalvesAlgo


class Fetching(HalvesAlgo):
    name = "xp-fetch"
