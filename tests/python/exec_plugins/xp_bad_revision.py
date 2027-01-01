"""Contract revisions that this core does not take: one above its highest, and 2 without the method
that 2 adds."""

from xp_good import HalvesAlgo


class NextRevision(HalvesAlgo):
    name = "xp-next"
    contract_revision = 3


class NoNextStep(HalvesAlgo):
    name = "xp-no-next-step"
    contract_revision = 2
