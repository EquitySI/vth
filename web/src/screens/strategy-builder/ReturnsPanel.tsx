import { useCallback, useRef, useState } from "react";
import { strategiesReturns, type ReturnsCandidate, type ReturnsView } from "../../api/strategies";
import { Badge, Button, Card, Notice, Skeleton, Stack, Table, Text } from "../../design/primitives";
import { errorText } from "../../api/cli";
import { formatCount, formatDate, formatPercent } from "../shared/format";
import { SLOW_AFTER_MS } from "../shared/state";
import { REFUSAL, candidateOf, correlationText, dailyPercent, periodLine, refusalOf, type ReturnsRefusal } from "./returns";

// The answer of `strategies returns` under the Candidates step: the period the candidates share, each candidate's own
// backtest of the target, the correlation of their daily returns, and the labels that say what it is not (no profile, not
// saved, cannot run). A refusal says which reason stopped it and what to do; it is drawn from the command's reason.

export type ReturnsState =
  | { status: "idle" }
  | { status: "loading"; slow: boolean }
  | { status: "ready"; view: ReturnsView; asked: string[] }
  | { status: "refused"; refusal: ReturnsRefusal; asked: string[] }
  | { status: "failed"; message: string };

/** Shows the returns of `candidates` on `target`; a second press while one is on its way sends nothing. */
export function useReturnsView(ask: typeof strategiesReturns = strategiesReturns) {
  const [state, setState] = useState<ReturnsState>({ status: "idle" });
  const asking = useRef(false);
  const show = useCallback(
    (target: string, candidates: readonly string[]) => {
      if (asking.current) {
        return;
      }
      const asked = [...candidates];
      asking.current = true;
      setState({ status: "loading", slow: false });
      const slow = setTimeout(() => setState((now) => (now.status === "loading" ? { status: "loading", slow: true } : now)), SLOW_AFTER_MS);
      ask(target, asked).then(
        (view) => setState({ status: "ready", view, asked }),
        (error: unknown) => {
          const refusal = refusalOf(error);
          setState(refusal ? { status: "refused", refusal, asked } : { status: "failed", message: errorText(error) });
        },
      ).finally(() => {
        clearTimeout(slow);
        asking.current = false;
      });
    },
    [ask],
  );
  return { state, show };
}

function Labels() {
  return (
    <Stack direction="row" gap={2} wrap>
      <Badge label="Research only" tone="info" />
      <Badge label="No profile" quiet />
      <Badge label="Not saved" quiet />
      <Badge label="Cannot run on an account" quiet />
    </Stack>
  );
}

function Candidates({ view }: { view: ReturnsView }) {
  return (
    <Table
      label="Candidates of the Returns view"
      dense
      rows={view.candidates}
      rowKey={(row: ReturnsCandidate) => row.candidate}
      columns={[
        { key: "candidate", header: "Candidate", primary: true, keep: true, cell: (row: ReturnsCandidate) => <Text weight="medium">{row.candidate}</Text> },
        { key: "run", header: "Backtest", cell: (row) => <Text variant="mono" size="sm">{row.run}</Text> },
        { key: "days", header: "Days", align: "end", cell: (row) => <Text variant="number">{formatCount(row.days)}</Text> },
        { key: "first", header: "From", cell: (row) => <Text size="sm">{formatDate(row.first_day)}</Text> },
        { key: "last", header: "To", cell: (row) => <Text size="sm">{formatDate(row.last_day)}</Text> },
        { key: "mean", header: "Mean a day", align: "end", cell: (row) => <Text variant="number">{dailyPercent(row.mean)}</Text> },
        { key: "vol", header: "Volatility a day", align: "end", cell: (row) => <Text variant="number">{dailyPercent(row.vol)}</Text> },
        { key: "total", header: "Total return", align: "end", cell: (row) => <Text variant="number">{formatPercent(row.total_return)}</Text> },
      ]}
    />
  );
}

type MatrixRow = { name: string; values: (number | null)[] };

function Correlation({ view }: { view: ReturnsView }) {
  const { names, matrix } = view.correlation;
  if (names.length < 2) {
    return <Text size="sm" tone="muted">One candidate: there is no pair to correlate.</Text>;
  }
  const rows: MatrixRow[] = names.map((name, at) => ({ name, values: matrix[at] ?? [] }));
  return (
    <Table
      label="Correlation of the daily returns"
      dense
      rows={rows}
      rowKey={(row: MatrixRow) => row.name}
      columns={[
        { key: "name", header: "Candidate", primary: true, keep: true, cell: (row: MatrixRow) => <Text weight="medium">{row.name}</Text> },
        ...names.map((name, at) => ({
          key: `c${at}`,
          header: name,
          align: "end" as const,
          cell: (row: MatrixRow) => <Text variant="number">{correlationText(row.values[at] ?? null)}</Text>,
        })),
      ]}
    />
  );
}

function Refused({ refusal, asked }: { refusal: ReturnsRefusal; asked: string[] }) {
  const words = refusal.reason ? REFUSAL[refusal.reason] : null;
  return (
    <Notice tone="danger" title={words?.title ?? "The Returns view was refused"}>
      <Stack gap={2}>
        {refusal.problems.length > 0 ? (
          refusal.problems.map((problem) => {
            const who = candidateOf(problem.field, asked);
            return (
              <Stack key={`${problem.field} ${problem.message}`} direction="row" gap={2} align="baseline" wrap>
                {who ? <Badge label={who} quiet /> : null}
                <Text>{problem.message}</Text>
              </Stack>
            );
          })
        ) : (
          <Text>{refusal.message}</Text>
        )}
        {words ? (
          <Stack gap={0}>
            <Text weight="medium">What to do</Text>
            <Text>{words.todo}</Text>
          </Stack>
        ) : null}
        <Text size="sm" tone="muted">Nothing was saved.</Text>
      </Stack>
    </Notice>
  );
}

export interface ReturnsPanelProps {
  state: ReturnsState;
  onRetry: () => void;
  /** Takes the same candidates to the strategy steps. */
  onMakeStrategy: () => void;
}

export function ReturnsPanel({ state, onRetry, onMakeStrategy }: ReturnsPanelProps) {
  if (state.status === "idle") {
    return null;
  }
  if (state.status === "loading") {
    return <Skeleton label="Reading the returns" shape="table" rows={3} slow={state.slow} />;
  }
  if (state.status === "failed") {
    return (
      <Notice tone="danger" title="The returns did not load" action={{ label: "Try again", onPress: onRetry }}>
        {state.message}
      </Notice>
    );
  }
  if (state.status === "refused") {
    return <Refused refusal={state.refusal} asked={state.asked} />;
  }
  const { view } = state;
  return (
    <Card
      title="Returns view"
      actions={<Button label="Make a strategy from this" variant="secondary" size="sm" onPress={onMakeStrategy} />}
    >
      <Stack gap={3}>
        <Labels />
        <Text weight="medium">{periodLine(view)}</Text>
        <Stack gap={1}>
          {view.notes.map((note) => (
            <Text key={note} size="sm" tone="muted">{note}</Text>
          ))}
        </Stack>
        <Candidates view={view} />
        <Correlation view={view} />
      </Stack>
    </Card>
  );
}
