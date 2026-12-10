import type { BuilderChoices, FitCorrelation, StrategyFit } from "../../design/contract/strategies";
import {
  Badge,
  Button,
  Card,
  Columns,
  DenseTable,
  EmptyState,
  HeatGrid,
  Notice,
  Segmented,
  Select,
  Skeleton,
  Stack,
  Text,
  TextField,
} from "../../design/primitives";
import { formatCount, plural } from "../shared/format";
import { OUTCOME_WORD, correlationOfPair, defaultNote, outcomeText, outcomeTone } from "../strategy-shared/words";
import { Failed, Refused, StepBar, problemOf } from "./parts";
import { DEFAULTS, MAX_CANDIDATES, busy, correlationChanges, listed, outcomeCounts, type BuilderAction, type BuilderModel } from "./model";

// Step 2: the heat map of the daily returns' correlation, and beside it what the filter makes of each candidate.

export interface CorrelationStepProps {
  choices: BuilderChoices;
  model: BuilderModel;
  dispatch: (action: BuilderAction) => void;
  onRun: () => void;
  onCandidates: () => void;
  onNext: () => void;
}

/** Candidates a grid shows in narrow cells, and rows before it scrolls inside itself. */
const COMPACT_FROM = 6;
const VISIBLE_ROWS = 20;

const two = (value: number | null) => (value === null ? "unknown" : value.toFixed(2));

/** "trend_atr and vol_target: 0.57 over the last 252 days, 0.33 over the full history" */
function unstableLine(correlation: FitCorrelation, [a, b]: readonly [string, string], window: number): string {
  return `${a} and ${b}: ${two(correlationOfPair(correlation, a, b, "recent"))} over the last ${window} days, ${two(correlationOfPair(correlation, a, b, "full"))} over the full history`;
}

function noValue(fit: StrategyFit, name: string): string | null {
  const candidate = fit.candidates.find((entry) => entry.alpha === name);
  if (candidate?.next === "unknown") {
    return `${name} has ${formatCount(candidate.days)} of ${fit.request.correlation.min_days} days`;
  }
  return candidate?.next === "zero_volatility" ? `${name} does not move` : null;
}

function Matrix({ fit, model, dispatch }: { fit: StrategyFit; model: BuilderModel; dispatch: (action: BuilderAction) => void }) {
  const { correlation, request } = fit;
  const names = correlation.alphas;
  const window = request.correlation.window_days;
  const has = (pairs: readonly (readonly [string, string])[], a: string, b: string) => pairs.some(([x, y]) => (x === a && y === b) || (x === b && y === a));
  const pairs = [...correlation.unstable];
  const ranked = correlation.rank_gap;
  const shown = pairs.slice(0, 4);
  return (
    <Card
      title="Correlation of daily returns"
      padding={3}
      actions={
        <Segmented
          label="Period of the correlation"
          size="sm"
          value={model.matrix}
          options={[
            { value: "recent", label: `Last ${window} days` },
            { value: "full", label: "Full history" },
          ]}
          onChange={(which) => dispatch({ type: "matrix", which: which === "full" ? "full" : "recent" })}
        />
      }
    >
      <Stack gap={2}>
        <HeatGrid
          label={`Correlation of the candidates, ${model.matrix === "recent" ? `the last ${window} shared days` : "every shared day"}`}
          names={names}
          values={correlation[model.matrix]}
          format={(value) => value.toFixed(2)}
          compact={names.length > COMPACT_FROM}
          visibleRows={names.length > VISIBLE_ROWS ? VISIBLE_ROWS : undefined}
          missing={{
            text: "unknown",
            reason: (row, column) => noValue(fit, names[row] ?? "") ?? noValue(fit, names[column] ?? "") ?? "too few shared days",
          }}
          flag={(row, column) => {
            const a = names[row] ?? "";
            const b = names[column] ?? "";
            if (has(correlation.unstable, a, b)) {
              return `Unstable: ${two(correlationOfPair(correlation, a, b, "recent"))} recent, ${two(correlationOfPair(correlation, a, b, "full"))} full history`;
            }
            return has(ranked, a, b) ? "Unstable: Pearson and Spearman differ" : undefined;
          }}
        />
        {pairs.length + ranked.length > 0 ? (
          <Stack gap={1}>
            <Text size="sm" weight="medium">{`≠ ${plural(pairs.length + ranked.length, "unstable pair")}: the two values differ by more than ${request.correlation.unstable_gap}`}</Text>
            {shown.map((pair) => (
              <Text key={pair.join()} size="sm">{unstableLine(correlation, pair, window)}</Text>
            ))}
            {pairs.length > shown.length ? <Text size="sm" tone="muted">{`And ${formatCount(pairs.length - shown.length)} more, each marked in the grid.`}</Text> : null}
            {ranked.map(([a, b]) => (
              <Text key={`rank ${a} ${b}`} size="sm">{`${a} and ${b}: Pearson and Spearman differ`}</Text>
            ))}
          </Stack>
        ) : (
          <Text size="sm" tone="muted">No unstable pair: the recent and full values agree.</Text>
        )}
      </Stack>
    </Card>
  );
}

interface Line {
  alpha: string;
  /** Its place in the grid, from 1; null for one added since. */
  at: number | null;
}

function Threshold({ model, dispatch }: { model: BuilderModel; dispatch: (action: BuilderAction) => void }) {
  return (
    <TextField
      label="Duplicate threshold"
      value={model.settings.threshold}
      inputMode="decimal"
      readOnly={busy(model)}
      error={problemOf(model, "correlation.threshold")}
      hint={`${defaultNote(DEFAULTS.threshold)}. 0.3 to 0.99. A pair at it or higher is a duplicate and the lower Sharpe is dropped; a strongly negative pair is not.`}
      onChange={(threshold) => dispatch({ type: "setting", patch: { threshold } })}
    />
  );
}

function Outcomes({ choices, fit, model, dispatch }: { choices: BuilderChoices; fit: StrategyFit; model: BuilderModel; dispatch: (action: BuilderAction) => void }) {
  const locked = busy(model);
  const lines: Line[] = [
    ...fit.correlation.alphas.map((alpha, index) => ({ alpha, at: index + 1 })),
    ...model.candidates.filter((alpha) => !fit.correlation.alphas.includes(alpha)).map((alpha) => ({ alpha, at: null })),
  ];
  const context = { correlation: fit.correlation, minDays: fit.request.correlation.min_days };
  const left = choices.library.filter((row) => !row.error && !model.candidates.includes(row.name));
  return (
    <Card title="Candidates" actions={<Text size="sm" tone="muted">Untick one, or add one, and run again</Text>} padding={3}>
      <Stack gap={2}>
        <Threshold model={model} dispatch={dispatch} />
        <DenseTable
          label="Outcome of each candidate"
          rows={lines}
          rowKey={(line) => line.alpha}
          picks={{
            picked: model.candidates,
            limit: MAX_CANDIDATES,
            locked,
            onToggle: (alpha) => dispatch({ type: "toggle", alpha }),
            label: (line) => `Tick ${line.alpha}`,
          }}
          columns={[
            { key: "at", header: "#", means: "number in the grid", align: "end", cell: (line) => <Text variant="number" tone="muted">{line.at ?? "-"}</Text> },
            { key: "alpha", header: "Alpha", primary: true, clip: true, full: (line) => line.alpha, cell: (line) => line.alpha },
            {
              key: "outcome",
              header: "Outcome",
              cell: (line) => {
                if (!model.candidates.includes(line.alpha)) {
                  return <Badge label="Unticked" quiet />;
                }
                const candidate = fit.candidates.find((entry) => entry.alpha === line.alpha);
                if (!candidate) {
                  return <Badge label="Added: run again" tone="info" />;
                }
                const text = outcomeText(candidate, context);
                return <Badge label={text || OUTCOME_WORD[candidate.next]} tone={outcomeTone(candidate.next)} />;
              },
            },
          ]}
        />
        <Select
          label="Add a candidate"
          value=""
          searchable
          disabled={locked || model.candidates.length >= MAX_CANDIDATES}
          placeholder={model.candidates.length >= MAX_CANDIDATES ? "40 are ticked, the most a fit takes" : "Pick an alpha"}
          options={left.map((row) => ({ value: row.name, label: row.name, detail: row.description || undefined }))}
          onChange={(alpha) => dispatch({ type: "toggle", alpha })}
        />
      </Stack>
    </Card>
  );
}

export function CorrelationStep({ choices, model, dispatch, onRun, onCandidates, onNext }: CorrelationStepProps) {
  const fit = model.correlation;
  const locked = busy(model);
  const changes = correlationChanges(model);
  const count = model.candidates.length;
  const running = model.job?.kind === "correlation" || model.sending?.kind === "correlation";
  return (
    <>
      <Refused model={model} kind="correlation" onCandidates={onCandidates} />
      <Failed model={model} kind="correlation" onRetry={onRun} />
      {changes.length > 0 && !running ? (
        <Notice tone="warning" title="This result is out of date">
          {`You changed ${listed(changes)} after this check. The grid and the outcomes are of the earlier choices.`}
        </Notice>
      ) : null}
      {!fit ? <Threshold model={model} dispatch={dispatch} /> : null}
      {fit ? (
        <Columns ratio="3:2" main={<Matrix fit={fit} model={model} dispatch={dispatch} />} side={<Outcomes choices={choices} fit={fit} model={model} dispatch={dispatch} />} />
      ) : running ? (
        <Skeleton label="Waiting for the correlation" shape="chart" />
      ) : model.failed || model.refused ? null : (
        <EmptyState icon="layers" title="Correlation not checked yet" action={{ label: "Check correlation", onPress: onRun }}>
          <Text tone="muted">{`It runs one backtest per candidate (${count}) and correlates their daily returns.`}</Text>
        </EmptyState>
      )}
      <StepBar
        label="Correlation"
        note={
          <>
            <Text weight="medium">{fit ? outcomeCounts(fit) : plural(count, "candidate")}</Text>
            <Text size="sm" tone="muted">{fit ? `of ${plural(fit.candidates.length, "candidate")} in the next window` : "Not checked yet"}</Text>
          </>
        }
      >
        <Button label="Change the candidates" variant="ghost" onPress={onCandidates} />
        {fit ? <Button label="Run again" variant="secondary" disabled={locked || count < 2} onPress={onRun} /> : null}
        <Button label="Continue to Combine" disabled={!fit || locked || count === 0} onPress={onNext} />
      </StepBar>
    </>
  );
}
