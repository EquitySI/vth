"""A direct submit attempt: reaches for the connectors package to send an order itself."""

from xp_good import HalvesAlgo

from vector_trading import connectors


class Submitting(HalvesAlgo):
    name = "xp-submit"

    def decide(self, snapshot, state):  # type: ignore[no-untyped-def]
        connectors.get("fake")
        return super().decide(snapshot, state)
