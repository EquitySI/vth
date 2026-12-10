import type { StrategyFit, StrategyHoldout, StrategySeries } from "../../design/contract/strategies";
import type { StrategiesClient } from "./client";
import { useResource } from "../shared/resource";
import { useHoldoutLook } from "./holdout";
import { loadSeries } from "./series";
import { StrategyResults } from "./StrategyResults";

// StrategyResults wired to the API: it loads the run's series and runs the look at the holdout. The builder and
// the detail render this one.

export interface StrategyResultsPanelProps {
  api: StrategiesClient;
  fit: StrategyFit;
  /** The look the fit already had, if any (`lookOf`, or the detail's newest look). */
  holdout: StrategyHoldout | null;
  now: () => string;
}

function Panel({ api, fit, holdout, now }: StrategyResultsPanelProps) {
  const series = useResource<StrategySeries>((signal) => loadSeries(api, fit.run, signal), { now });
  const { look, actions } = useHoldoutLook(api, fit.run, holdout);
  return <StrategyResults fit={fit} series={series.state} onRetrySeries={series.retry} look={look} actions={actions} />;
}

/** Another fit starts anew: its own series and its own look. */
export function StrategyResultsPanel(props: StrategyResultsPanelProps) {
  return <Panel key={props.fit.run} {...props} />;
}
