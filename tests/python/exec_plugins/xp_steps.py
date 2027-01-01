"""An algorithm of contract revision 2: the one of ``xp_good`` with the one method that 2 adds."""

from xp_good import HalvesAlgo

from vector_trading.services.execution import Step, StepView, follow


class StepsAlgo(HalvesAlgo):
    contract_revision = 2

    def next_step(self, view: StepView) -> Step:
        return follow(view)
