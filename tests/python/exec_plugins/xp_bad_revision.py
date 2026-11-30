"""Declares a contract revision this core does not implement."""

from xp_good import HalvesAlgo


class NextRevision(HalvesAlgo):
    name = "xp-next"
    contract_revision = 2
