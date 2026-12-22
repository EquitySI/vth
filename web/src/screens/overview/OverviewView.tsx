import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ExamplesView } from "../../design/contract/overview";
import { Button, Card, EmptyState, Screen, Text } from "../../design/primitives";
import { ExamplesConfirm, ExamplesStatus, type ExamplesActions } from "../generate-examples/ExamplesLayer";
import { canGenerate } from "../generate-examples/examples";
import { QuickActions, TwoColumns, UpdatedLine } from "../research-home/parts";
import { useNow } from "../shared/clock";
import { formatDateTime } from "../shared/format";
import { homeAttention } from "./attention";
import { Figures, LiveCard } from "./Cards";
import { ErrorNotice } from "./ErrorNotice";
import { HomeRunsCard } from "./HomeCards";
import { AgentsCard, JobsCard, PulseCard } from "./HomeMore";
import { MARKED, type MarkKey } from "./marks";
import { ALL_CARDS, CARDS, CARD_TITLE, anySlow, firstError, loadingCards, overviewMode, type CardKey, type OverviewCards } from "./overview";
import { AttentionCard, QUICK_ACTIONS } from "./summary";

// S-03: Home on the PC (Spec 16 sections 13.1, 18.3; UX-05): the quick actions, a strip of figures (live accounts,
// paper, jobs, unread alerts, agents replying now), Needs attention when something does, then two columns of cards
// (accounts, agents and jobs; latest runs and the week's research). A card that changed while the screen was open says
// Updated, and a run that came in says New, until Mark as seen. Halt on a live account asks first with the halt sheet of
// the app, which the screen's container draws.

export interface OverviewViewProps {
  cards: OverviewCards;
  /** `examples status` and the flow that Generate examples runs (S-35). */
  examples: ScreenState<ExamplesView>;
  examplesActions: ExamplesActions;
  /** Home reads the agents, the jobs, the week's research and the critical alerts: their cards are drawn. */
  more?: boolean | undefined;
  /** Cards that changed while the screen was open. */
  updated?: readonly MarkKey[] | undefined;
  /** Runs that came into Latest runs while the screen was open: marked New. */
  fresh?: readonly string[] | undefined;
  /** Clear the Updated and New marks. */
  onSeen?: (() => void) | undefined;
  /** Cancel a job of the Jobs card: the button is busy until the answer comes. */
  onCancelJob?: ((id: string) => unknown) | undefined;
  onRetry: (card: CardKey | "all") => void;
  onRefresh: () => void;
  onOpen: (address: string) => void;
  /** A Halt button of a live account was pressed: the container asks. */
  onHaltAsk: (key: string) => void;
  /** Where the Live accounts figure opens: Live (`/live`), or the account center while Live is not built. */
  liveAddress?: string | undefined;
  /** Whether the app has a screen at this address; a quick action to a view not built yet is left out. */
  exists?: ((address: string) => boolean) | undefined;
}

export function OverviewView(props: OverviewViewProps) {
  const { examples, examplesActions, onOpen, onRetry, onRefresh } = props;
  const now = useNow();
  const more = props.more ?? false;
  const sources = more ? ALL_CARDS : CARDS;
  const mode = overviewMode(props.cards, examples, sources);
  const cards = mode === "loading" ? loadingCards(anySlow(props.cards, sources) || examples.slow) : props.cards;
  const at = cards.counts.fetched_at ?? cards.recent.fetched_at ?? cards.paper.fetched_at;
  const model = examples.data;
  const retry = (key: CardKey) => () => onRetry(key);
  const updated = MARKED.filter((key) => (props.updated ?? []).includes(key) && (more || !MORE_ONLY.includes(key)));
  const fresh = props.fresh ?? [];
  const exists = props.exists ?? (() => true);
  const onSeen = props.onSeen ?? (() => undefined);

  let body: ReactNode;
  if (mode === "error") {
    const error = firstError(cards, sources);
    body = error ? <ErrorNotice title="Home did not load" error={error} onRetry={() => onRetry("all")} /> : null;
  } else if (mode === "empty") {
    body = (
      <>
        {model ? <ExamplesStatus examples={model} actions={examplesActions} /> : null}
        <Empty onGenerate={examplesActions.onAsk} disabled={model ? !canGenerate(model) : false} />
      </>
    );
  } else {
    const attention = homeAttention({ live: cards.live.data, recent: cards.recent.data, critical: more ? cards.critical.data : null }, now);
    const marked = (key: MarkKey) => updated.includes(key);
    body = (
      <>
        {updated.length > 0 ? <UpdatedLine names={updated.map((key) => CARD_TITLE[key])} onSeen={onSeen} /> : null}
        {model ? <ExamplesStatus examples={model} actions={examplesActions} /> : null}
        <Figures cards={cards} liveAddress={props.liveAddress ?? "/live"} onOpen={onOpen} onShowJobs={examplesActions.onShowJobs} onRetry={onRetry} agents={more} />
        <AttentionCard items={attention} onOpen={onOpen} />
        <TwoColumns
          left={
            <>
              <LiveCard state={cards.live} onRetry={retry("live")} updated={marked("live")} onOpen={onOpen} onHalt={props.onHaltAsk} says />
              {more ? <AgentsCard state={cards.agents} onRetry={retry("agents")} updated={marked("agents")} onOpen={onOpen} /> : null}
              {more ? (
                <JobsCard
                  state={cards.jobList}
                  onRetry={retry("jobList")}
                  updated={marked("jobList")}
                  onOpen={onOpen}
                  onShowAll={examplesActions.onShowJobs}
                  onCancel={(id) => props.onCancelJob?.(id)}
                />
              ) : null}
            </>
          }
          right={
            <>
              <HomeRunsCard state={cards.recent} onRetry={retry("recent")} updated={marked("recent")} fresh={fresh} onOpen={onOpen} />
              {more ? <PulseCard state={cards.pulse} onRetry={retry("pulse")} updated={marked("pulse")} onOpen={onOpen} /> : null}
            </>
          }
        />
      </>
    );
  }

  const generate = model && !model.status?.generated ? (
    <Button label="Generate examples" icon="sparkles" size="sm" variant="secondary" popup="dialog" disabled={!canGenerate(model)} needsMain={false} onPress={examplesActions.onAsk} />
  ) : null;
  // Generate examples asks here, over Home (S-35): the confirmation is a dialog, the run is a card of Home.
  return (
    <>
    <Screen
      title="Home"
      large
      subtitle={at ? `As of ${formatDateTime(at)} UTC` : undefined}
      aside={
        mode === "cards" ? (
          <QuickActions
            actions={QUICK_ACTIONS.filter((action) => exists(action.address))}
            onOpen={onOpen}
            extra={
              <>
                {generate}
                <Button
                  label="Refresh"
                  icon="refresh"
                  iconOnly
                  variant="ghost"
                  size="sm"
                  needsMain={false}
                  busy={sources.some((key) => cards[key].stale && !cards[key].error)}
                  onPress={onRefresh}
                />
              </>
            }
          />
        ) : undefined
      }
    >
      {body}
    </Screen>
    {model?.phase === "confirm" ? <ExamplesConfirm actions={examplesActions} /> : null}
    </>
  );
}

/** The marks of the cards only drawn when Home reads them. */
const MORE_ONLY: readonly MarkKey[] = ["agents", "jobList", "pulse"];

/** Nothing here yet (Spec 16 section 18.3): the first thing to do, in the words of the spec. */
function Empty({ onGenerate, disabled }: { onGenerate: () => void; disabled: boolean }) {
  return (
    <Card padding={5}>
      <EmptyState icon="sparkles" title="Nothing here yet." action={disabled ? undefined : { label: "Generate examples", onPress: onGenerate }}>
        <Text tone="muted">
          Generate examples makes demo alphas, simulated data, runs and agents on this PC, so there is something to open. Nothing leaves this PC.
        </Text>
        <Text tone="muted">
          or run <Text variant="mono">vth data sample</Text>, then a backtest from Alpha Studio
        </Text>
      </EmptyState>
    </Card>
  );
}
