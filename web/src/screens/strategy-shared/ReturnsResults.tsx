import { useState } from "react";
import type { ReturnsCombined, ReturnsView } from "../../api/strategies";
import type { Outcome } from "../../design/contract/strategies";
import { BlockTable, Button, Card, LineChart, LineSwatch, Stack, Table, Text, type ChartSeries } from "../../design/primitives";
import { formatCompact } from "../run-detail/format";
import { formatMoney, formatMonth, formatPercent, plural } from "../shared/format";
import { blockRows } from "./metrics";
import { combinedLines, foldStarts } from "./series";
import { OUTCOME_WORD, dayText, methodName } from "./words";

// The results of a combined Returns view (Spec 16 section 18.37, Spec 40 section 18): its figures beside equal weight, the
// growth and the drawdown, each fold with its weights and what it dropped, and the weights for the next days. Every figure is
// the command's own; nothing is calculated here, and nothing can be saved.

/** Folds drawn before "Show more". */
export const FOLDS_PAGE = 12;

type Fold = ReturnsCombined["folds"][number];
type Dropped = Fold["dropped"][number];

/** A weight or a drawdown. */
const percent = (value: number) => formatPercent(value, { decimals: 1 });

/** The names of the lines beside their pattern, so a line is never told apart by colour alone. */
export function LineKey({ series }: { series: readonly ChartSeries[] }) {
  return (
    <Stack direction="row" gap={3} wrap>
      {series.map((line) => (
        <Stack key={line.id} direction="row" gap={1} align="center">
          <LineSwatch color={line.color} dash={line.dash} />
          <Text size="sm">{line.label}</Text>
        </Stack>
      ))}
    </Stack>
  );
}

/** "rev_demo: duplicate of mom_demo", "rev_demo: below the floor" */
export function droppedText({ candidate, reason, of }: Dropped): string {
  if (reason === "duplicate" && of) {
    return `${candidate}: duplicate of ${of}`;
  }
  return `${candidate}: ${(OUTCOME_WORD[reason as Outcome] ?? reason).toLowerCase()}`;
}

function Charts({ combined }: { combined: ReturnsCombined }) {
  const lines = combinedLines(combined.series);
  const ends = lines.equity.map((line) => `${line.label} ends at ${formatMoney(line.points.at(-1)?.v)}`).join("; ");
  const low = lines.drawdown.map((line) => `${line.label} ends at ${formatPercent(line.points.at(-1)?.v, { decimals: 1 })}`).join("; ");
  const marks = foldStarts(combined.folds);
  return (
    <Card title="Growth of 10,000 and drawdown">
      <Stack gap={2}>
        <LineKey series={lines.equity} />
        <LineChart
          label={`Combined equity against equal weight: ${ends}`}
          name="Combined equity"
          series={lines.equity}
          marks={marks}
          baseline={10_000}
          yFormat={formatCompact}
          xFormat={formatMonth}
          valueFormat={(value) => formatMoney(value)}
          height={200}
        />
        <Text size="sm" tone="muted">Thin vertical lines: the first day of each fold.</Text>
        <Text size="sm" tone="muted" weight="medium">Drawdown</Text>
        <LineChart
          label={`Drawdown of the combination: ${low}`}
          name="Drawdown"
          series={lines.drawdown}
          marks={marks}
          domain={{ max: 0 }}
          yFormat={(value) => formatPercent(value, { decimals: 0 })}
          xFormat={formatMonth}
          valueFormat={percent}
          height={110}
        />
      </Stack>
    </Card>
  );
}

function Folds({ folds }: { folds: readonly Fold[] }) {
  const [shown, setShown] = useState(FOLDS_PAGE);
  const left = folds.length - shown;
  const days = (period: Fold["test"]) => <Text size="sm">{`${dayText(period.start)} to ${dayText(period.end)}`}</Text>;
  return (
    <Card title="Folds" actions={<Text size="sm" tone="muted">{plural(folds.length, "fold")}</Text>}>
      <Stack gap={2}>
        <Table
          label="Folds of the combination"
          dense
          rows={folds.slice(0, shown)}
          rowKey={(fold: Fold) => String(fold.fold)}
          columns={[
            { key: "fold", header: "Fold", primary: true, cell: (fold: Fold) => <Text weight="medium" variant="number">{String(fold.fold + 1)}</Text> },
            { key: "train", header: "Fitted on", cell: (fold) => days(fold.train) },
            { key: "test", header: "Judged on", cell: (fold) => days(fold.test) },
            { key: "method", header: "Method", cell: (fold) => <Text size="sm">{methodName(fold.method_used, true)}</Text> },
            {
              key: "weights",
              header: "Weights",
              wide: true,
              cell: (fold) => (
                <Stack direction="row" gap={2} wrap>
                  {fold.members.map((member) => (
                    <Text key={member.candidate} size="sm" nowrap>{`${member.candidate} ${percent(member.weight)}`}</Text>
                  ))}
                </Stack>
              ),
            },
            {
              key: "dropped",
              header: "Dropped",
              wide: true,
              cell: (fold) =>
                fold.dropped.length === 0 ? (
                  <Text size="sm" tone="muted">-</Text>
                ) : (
                  <Stack gap={0}>
                    {fold.dropped.map((entry) => (
                      <Text key={entry.candidate} size="sm">{droppedText(entry)}</Text>
                    ))}
                  </Stack>
                ),
            },
          ]}
        />
        {left > 0 ? <Button label={`Show ${Math.min(FOLDS_PAGE, left)} more`} variant="secondary" size="sm" onPress={() => setShown(shown + FOLDS_PAGE)} /> : null}
      </Stack>
    </Card>
  );
}

export interface ReturnsResultsProps {
  view: ReturnsView;
  combined: ReturnsCombined;
  /** Takes the same candidates to the strategy steps. */
  onMakeStrategy: () => void;
}

export function ReturnsResults({ view, combined, onMakeStrategy }: ReturnsResultsProps) {
  const { metrics, folds, next } = combined;
  const first = folds[0];
  const last = folds.at(-1);
  return (
    <Stack gap={3}>
      <Card
        title="Results"
        actions={
          <Text size="sm" tone="muted">{`${view.target}, ${view.dataset}, ${methodName(combined.method)}`}</Text>
        }
      >
        <Stack gap={2}>
          {first && last ? <Text size="sm" tone="muted">{`Out of sample ${dayText(first.test.start)} to ${dayText(last.test.end)}, ${plural(folds.length, "fold")}`}</Text> : null}
          <BlockTable
            label="Figures of the combination"
            columns={[
              { title: "Out of sample", mark: "Result" },
              { title: "In sample", note: `mean of ${plural(folds.length, "fold")}` },
              { title: "Equal weight", note: "same members" },
            ]}
            rows={blockRows([metrics.out_of_sample, metrics.in_sample, metrics.equal_weight])}
          />
          <Text size="sm" tone="muted">Net of the fees and slippage of each candidate's own backtest.</Text>
        </Stack>
      </Card>
      <Charts combined={combined} />
      <Folds folds={folds} />
      <Card title="Weights for the next days" actions={<Text size="sm" tone="muted">{methodName(next.method_used, true)}</Text>}>
        <Table
          label="Weights for the next days"
          dense
          rows={next.members}
          rowKey={(member) => member.candidate}
          columns={[
            { key: "candidate", header: "Candidate", primary: true, keep: true, cell: (member) => <Text weight="medium">{member.candidate}</Text> },
            { key: "weight", header: "Weight", align: "end", cell: (member) => <Text variant="number">{percent(member.weight)}</Text> },
          ]}
        />
      </Card>
      <Card>
        <Stack gap={2} align="start">
          <Text>A Returns view is not saved and cannot run on an account. A strategy needs a profile for its fees, slippage and gates.</Text>
          <Button label="Make a strategy from this" onPress={onMakeStrategy} />
        </Stack>
      </Card>
    </Stack>
  );
}
