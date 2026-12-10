import { Card, KeyValue, Table, Text, type Column } from "../../design/primitives";
import { EMPTY, formatCount, formatPercent, formatRatio } from "../shared/format";
import { humanize, paramsText } from "./format";

// The folds of an optimization that was started with `--walk-forward` (Spec 12 section 3), as `runs show` stores them in
// the run's metrics. The form of S-11 does not start one; a run started from the terminal or by a script still shows here.
// Each fold has both its in-sample and its out-of-sample figure: training is never shown alone (Spec 16 section 9).

export interface Fold {
  fold: number;
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  params: Record<string, unknown> | null;
  train: number | null;
  test: number | null;
  error?: string | null;
}

export interface WalkSummary {
  mode: string;
  window_bars: number;
  step_bars: number;
  embargo_bars: number;
  folds: Fold[];
  stability_score: number | null;
  rank_stability: number | null;
  oos_total_return: number | null;
  oos_max_drawdown: number | null;
  positive_test_folds: number;
}

/** The walk-forward part of an optimization's metrics, when the run has one. */
export function walkOf(metrics: Record<string, unknown> | null | undefined): WalkSummary | null {
  const walk = metrics?.walk_forward as WalkSummary | undefined;
  return walk && Array.isArray(walk.folds) ? walk : null;
}

const day = (iso: string) => iso.slice(0, 10);
const period = (from: string, to: string) => `${day(from)} to ${day(to)}`;

export function WalkForwardCard({ walk, objective }: { walk: WalkSummary; objective: string }) {
  const columns: Column<Fold>[] = [
    { key: "fold", header: "Fold", primary: true, cell: (fold) => <Text variant="number" weight="bold">{formatCount(fold.fold)}</Text> },
    { key: "train_period", header: "Search period", optional: true, cell: (fold) => <Text size="sm" tone="muted" nowrap>{period(fold.train_start, fold.train_end)}</Text> },
    { key: "test_period", header: "Test period", optional: true, cell: (fold) => <Text size="sm" tone="muted" nowrap>{period(fold.test_start, fold.test_end)}</Text> },
    {
      key: "params",
      header: "Parameters",
      cell: (fold) => (fold.params ? <Text variant="mono">{paramsText(fold.params)}</Text> : <Text tone="muted">No eligible step</Text>),
    },
    { key: "train", header: "In-sample", align: "end", cell: (fold) => <Text variant="number">{formatRatio(fold.train)}</Text> },
    { key: "test", header: "Out-of-sample", align: "end", cell: (fold) => <Text variant="number" tone={fold.test !== null && fold.test < 0 ? "danger" : "default"}>{formatRatio(fold.test)}</Text> },
  ];
  return (
    <Card title="Walk-forward folds" actions={<Text size="sm" tone="muted">{`${walk.mode}, window ${formatCount(walk.window_bars)} bars, step ${formatCount(walk.step_bars)}, embargo ${formatCount(walk.embargo_bars)}`}</Text>}>
      <KeyValue
        columns="line"
        items={[
          { label: "Objective", value: humanize(objective) },
          { label: "Folds", value: formatCount(walk.folds.length) },
          { label: "Stability of the choice", value: walk.stability_score === null ? EMPTY : formatPercent(walk.stability_score, { decimals: 0 }) },
          { label: "Rank stability", value: formatRatio(walk.rank_stability) },
          { label: "Out-of-sample return", value: formatPercent(walk.oos_total_return, { decimals: 1 }) },
          { label: "Out-of-sample drawdown", value: formatPercent(walk.oos_max_drawdown, { decimals: 1 }) },
          { label: "Folds with a positive test", value: `${walk.positive_test_folds}/${walk.folds.length}` },
        ]}
      />
      <Table label="Walk-forward folds" dense columns={columns} rows={walk.folds} rowKey={(fold) => String(fold.fold)} />
    </Card>
  );
}
