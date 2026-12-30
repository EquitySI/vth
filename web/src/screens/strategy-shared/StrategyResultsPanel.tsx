import type { StrategyFit, StrategyHoldout, StrategySeries } from "../../design/contract/strategies";
import type { StrategiesClient } from "./client";
import { useResource } from "../shared/resource";
import { useHoldoutLook } from "./holdout";
import { HoldoutEquity } from "./HoldoutBlock";
import { loadHoldoutSeries, loadSeries, type HoldoutSeries } from "./series";
import { StrategyResults } from "./StrategyResults";

// StrategyResults wired to the API: it loads the run's series, runs the look at the holdout and loads the
// look's own series. The builder and the detail render this one.

export interface StrategyResultsPanelProps {
  api: StrategiesClient;
  fit: StrategyFit;
  /** The look the fit already had, if any (`lookOf`, or the detail's newest look). */
  holdout: StrategyHoldout | null;
  now: () => string;
}

/** The series the look stored on its own run, read once there is a look. */
function LookEquity({ api, run, cash, now }: { api: StrategiesClient; run: string; cash: number; now: () => string }) {
  const series = useResource<HoldoutSeries>((signal) => loadHoldoutSeries(api, run, signal), { now });
  return <HoldoutEquity series={series.state} cash={cash} onRetry={series.retry} />;
}

function Panel({ api, fit, holdout, now }: StrategyResultsPanelProps) {
  const series = useResource<StrategySeries>((signal) => loadSeries(api, fit.run, signal), { now });
  const { look, actions } = useHoldoutLook(api, fit.run, holdout);
  const cash = Number(fit.request.backtest.initial_cash ?? 10_000);
  const chart = look.holdout ? <LookEquity key={look.holdout.run} api={api} run={look.holdout.run} cash={cash} now={now} /> : null;
  return <StrategyResults fit={fit} series={series.state} onRetrySeries={series.retry} look={look} actions={actions} holdoutChart={chart} />;
}

/** Another fit starts anew: its own series and its own look. */
export function StrategyResultsPanel(props: StrategyResultsPanelProps) {
  return <Panel key={props.fit.run} {...props} />;
}
