import type { ReactNode } from "react";
import type { Period } from "../../design/contract/researchHome";
import { Button, Card, EmptyState, Screen, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { formatDateTime } from "../shared/format";
import { BestAlphasCard, DataCard, PeriodRunsCard, ProfilesCard, ResearchStrip, RunsPerDayCard, StrategiesCard } from "./Cards";
import { QueueCard, QuickActions, TwoColumns, UpdatedLine, type QuickAction } from "./parts";
import {
  RESEARCH_KEYS,
  RESEARCH_TITLE,
  anyResearchSlow,
  firstResearchError,
  loadingResearch,
  researchMode,
  type ResearchCards,
  type ResearchKey,
} from "./researchHome";

// The Research summary (`/research/summary`): the period control, a strip of figures, then two columns of cards, each
// with one Open link to the tab that has the rest. Every figure of the period counts the runs that started inside it.

export interface ResearchHomeViewProps {
  cards: ResearchCards;
  /** The period of the address: what the figures and the cards of runs count. */
  period: Period;
  /** The period control, at the end of the header's actions. */
  picker?: ReactNode | undefined;
  /** Cards that changed while the page was open. */
  updated?: readonly ResearchKey[] | undefined;
  /** Runs that arrived while the page was open: marked New. */
  fresh?: readonly string[] | undefined;
  onRetry: (card: ResearchKey | "all") => void;
  onRefresh: () => void;
  onSeen: () => void;
  onOpen: (address: string) => void;
  /** Widen the period to the next range, from a card that holds no run in it. */
  onWiden: () => void;
}

const QUICK_ACTIONS: readonly QuickAction[] = [
  { label: "New alpha", icon: "plus", address: "/research/alphas/new" },
  { label: "New book backtest", icon: "layers", address: "/research/runs/book" },
  { label: "Optimize", icon: "optimize", address: "/research/optimize" },
  { label: "Download data", icon: "download", address: "/research/datasets/download" },
];

export function ResearchHomeView(props: ResearchHomeViewProps) {
  const { onOpen, onRetry, onRefresh, onSeen, onWiden, period } = props;
  const mode = researchMode(props.cards);
  const cards = mode === "loading" ? loadingResearch(anyResearchSlow(props.cards)) : props.cards;
  const updated = props.updated ?? [];
  const fresh = props.fresh ?? [];
  const at = RESEARCH_KEYS.map((key) => cards[key].fetched_at).find((time) => time !== null) ?? null;
  const retry = (key: ResearchKey) => () => onRetry(key);

  let body: ReactNode;
  if (mode === "error") {
    const error = firstResearchError(cards);
    body = error ? <ErrorNotice title="Research did not load" error={error} onRetry={() => onRetry("all")} /> : null;
  } else if (mode === "empty") {
    body = (
      <Card padding={5}>
        <EmptyState
          icon="flask"
          title="Nothing here yet."
          action={{ label: "New alpha", onPress: () => onOpen("/research/alphas/new") }}
          secondaryAction={{ label: "Download data", onPress: () => onOpen("/research/datasets/download") }}
        >
          <Text tone="muted">Alphas, runs, strategies and data show here once you make them. Start with an alpha, and data to run it on.</Text>
        </EmptyState>
      </Card>
    );
  } else {
    body = (
      <>
        {updated.length > 0 ? <UpdatedLine names={updated.map((key) => RESEARCH_TITLE[key])} onSeen={onSeen} /> : null}
        <ResearchStrip cards={cards} period={period} onOpen={onOpen} />
        <TwoColumns
          left={
            <>
              <RunsPerDayCard state={cards.runs} period={period} onRetry={retry("runs")} onWiden={onWiden} onOpen={onOpen} updated={updated.includes("runs")} />
              <BestAlphasCard state={cards.alphas} period={period} onRetry={retry("alphas")} onWiden={onWiden} onOpen={onOpen} updated={updated.includes("alphas")} />
              <PeriodRunsCard state={runsOf(cards)} period={period} onRetry={retry("runs")} onWiden={onWiden} onOpen={onOpen} updated={updated.includes("runs")} fresh={fresh} />
            </>
          }
          right={
            <>
              <QueueCard state={cards.queue} onRetry={retry("queue")} onOpen={onOpen} updated={updated.includes("queue")} />
              <DataCard state={cards.data} onRetry={retry("data")} onOpen={onOpen} updated={updated.includes("data")} />
              <ProfilesCard state={cards.profiles} onRetry={retry("profiles")} onOpen={onOpen} updated={updated.includes("profiles")} />
              <StrategiesCard state={cards.strategies} onRetry={retry("strategies")} onOpen={onOpen} updated={updated.includes("strategies")} />
            </>
          }
        />
      </>
    );
  }

  return (
    <Screen
      title="Research"
      subtitle={at ? `As of ${formatDateTime(at)} UTC` : undefined}
      aside={
        <Stack direction="row" gap={2} align="center" wrap>
          {mode === "cards" ? (
            <QuickActions
              actions={QUICK_ACTIONS}
              onOpen={onOpen}
              extra={<Button label="Refresh" icon="refresh" iconOnly variant="ghost" size="sm" busy={RESEARCH_KEYS.some((key) => cards[key].stale && !cards[key].error)} onPress={onRefresh} />}
            />
          ) : null}
          {props.picker}
        </Stack>
      }
    >
      <Stack gap={3}>{body}</Stack>
    </Screen>
  );
}

/** The latest runs card reads the runs source: its rows are the head of `runs list` for the period. */
function runsOf(cards: ResearchCards) {
  const state = cards.runs;
  return { ...state, data: state.data ? state.data.latest : null, status: state.status === "full" && state.data && state.data.latest.length === 0 ? ("empty" as const) : state.status };
}
