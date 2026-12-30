import { useCallback, useRef, useState } from "react";
import { strategiesReturns, type ReturnsCandidate, type ReturnsView } from "../../api/strategies";
import { Badge, Button, Card, HeatGrid, Notice, Skeleton, Stack, Table, Text } from "../../design/primitives";
import { errorText } from "../../api/cli";
import { formatCount, formatDate, formatPercent } from "../shared/format";
import { SLOW_AFTER_MS } from "../shared/state";
import { COMPACT_FROM, VISIBLE_ROWS } from "./CorrelationStep";
import { ToDo } from "./parts";
import { ReturnsNote } from "./ReturnsNote";
import {
  REFUSAL,
  candidateOf,
  combineKey,
  correlationText,
  dailyPercent,
  periodLine,
  refusalOf,
  viewKey,
  weightsOf,
  type ReturnsChoice,
  type ReturnsRefusal,
} from "./returns";

// The answer of `strategies returns` under the Candidates step: the period the candidates share, each candidate's own
// backtest of the target, the correlation of their daily returns, and the labels that say what it is not (no profile, not
// saved, cannot run). A refusal says which reason stopped it and what to do; it is drawn from the command's reason.

export type ReturnsState =
  | { status: "idle" }
  | { status: "loading"; slow: boolean }
  | { status: "ready"; view: ReturnsView; asked: string[] }
  | { status: "refused"; refusal: ReturnsRefusal; asked: string[] }
  | { status: "failed"; message: string };

const IDLE: ReturnsState = { status: "idle" };

/** One question at a time: a second press of the same one sends nothing, and only the newest one's answer is kept. */
function useQuestion() {
  const [now, setNow] = useState<{ key: string; state: ReturnsState }>({ key: "", state: IDLE });
  const flying = useRef<{ key: string } | null>(null);
  const send = useCallback((key: string, candidates: readonly string[], question: (asked: string[]) => Promise<ReturnsView>) => {
    if (flying.current?.key === key) {
      return undefined;
    }
    const asked = [...candidates];
    const mine = { key };
    flying.current = mine;
    const say = (state: ReturnsState) => {
      if (flying.current === mine) {
        setNow({ key, state });
      }
    };
    say({ status: "loading", slow: false });
    const slow = setTimeout(() => say({ status: "loading", slow: true }), SLOW_AFTER_MS);
    return question(asked)
      .then(
        (view) => {
          say({ status: "ready", view, asked });
          return view;
        },
        (error: unknown) => {
          const refusal = refusalOf(error);
          say(refusal ? { status: "refused", refusal, asked } : { status: "failed", message: errorText(error) });
          return null;
        },
      )
      .finally(() => {
        clearTimeout(slow);
        if (flying.current === mine) {
          flying.current = null;
        }
      });
  }, []);
  /** Keeps an answer that came with another question, unless this one waits for its own. */
  const keep = useCallback((key: string, view: ReturnsView, asked: string[]) => {
    if (!flying.current) {
      setNow({ key, state: { status: "ready", view, asked } });
    }
  }, []);
  /** The state of `key`; an answer to another question is none. */
  const of = (key: string): ReturnsState => (now.key === key ? now.state : IDLE);
  return { state: now.state, send, keep, of };
}

/** The returns of the candidates (`show`) and their combination (`combine`). Each state belongs to the choice it was asked for,
 * so a change of the target, the candidates or the method takes the old answer away. */
export function useReturnsView(ask: typeof strategiesReturns = strategiesReturns) {
  const { state, send, keep, of: viewOf } = useQuestion();
  const { send: sendCombination, of: combinationOf } = useQuestion();
  const show = useCallback(
    (target: string, candidates: readonly string[]) => send(viewKey({ target, candidates }), candidates, (asked) => ask(target, asked)),
    [ask, send],
  );
  const combine = useCallback(
    (choice: ReturnsChoice) =>
      sendCombination(combineKey(choice), choice.candidates, async (asked) => {
        const view = await ask(choice.target, asked, weightsOf(choice));
        // The answer holds the view too; a refusal leaves the view as it was.
        keep(viewKey(choice), view, asked);
        return view;
      }),
    [ask, sendCombination, keep],
  );
  return {
    state,
    show,
    combine,
    viewOf: (choice: ReturnsChoice) => viewOf(viewKey(choice)),
    combinationOf: (choice: ReturnsChoice) => combinationOf(combineKey(choice)),
  };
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

function Correlation({ view }: { view: ReturnsView }) {
  const { names, matrix } = view.correlation;
  if (names.length < 2) {
    return <Text size="sm" tone="muted">One candidate: there is no pair to correlate.</Text>;
  }
  return (
    <Stack gap={2}>
      <Text weight="medium">Correlation of daily returns</Text>
      <HeatGrid
        label="Correlation of the candidates, every shared day"
        names={names}
        values={matrix}
        format={correlationText}
        compact={names.length > COMPACT_FROM}
        visibleRows={names.length > VISIBLE_ROWS ? VISIBLE_ROWS : undefined}
        missing={{ text: "unknown", reason: () => "too few shared days" }}
      />
    </Stack>
  );
}

/** A refusal of the view or of its combination, in the command's words with what to do. */
export function ReturnsRefused({ refusal, asked, onCandidates }: { refusal: ReturnsRefusal; asked: string[]; onCandidates?: (() => void) | undefined }) {
  const words = refusal.reason ? REFUSAL[refusal.reason] : null;
  return (
    <Notice
      tone="danger"
      title={words?.title ?? "The Returns view was refused"}
      {...(onCandidates ? { action: { label: "Change the candidates", onPress: onCandidates } } : {})}
    >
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
          <ToDo>{words.todo}</ToDo>
        ) : null}
        <Text size="sm" tone="muted">Nothing was saved.</Text>
      </Stack>
    </Notice>
  );
}

export interface ReturnsPanelProps {
  state: ReturnsState;
  /** The same choice is combined: there are weights, on the Results step. */
  combined?: boolean | undefined;
  onRetry: () => void;
  /** Takes the same candidates to the strategy steps. */
  onMakeStrategy: () => void;
}

export function ReturnsPanel({ state, combined, onRetry, onMakeStrategy }: ReturnsPanelProps) {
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
    return <ReturnsRefused refusal={state.refusal} asked={state.asked} />;
  }
  const { view } = state;
  return (
    <Card
      title="Returns view"
      actions={<Button label="Make a strategy from this" variant="secondary" size="sm" onPress={onMakeStrategy} />}
    >
      <Stack gap={3}>
        <ReturnsNote combined={combined} />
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
