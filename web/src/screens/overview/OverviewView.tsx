import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ExamplesView } from "../../design/contract/overview";
import { Button, Card, EmptyState, Grid, Screen, Text } from "../../design/primitives";
import { ExamplesStatus, type ExamplesActions } from "../generate-examples/ExamplesLayer";
import { canGenerate } from "../generate-examples/examples";
import { formatDateTime } from "../shared/format";
import { Figures, LiveCard, ShortcutsCard } from "./Cards";
import { ErrorNotice } from "./ErrorNotice";
import { HomeRunsCard } from "./HomeCards";
import { CARDS, anySlow, firstError, loadingCards, overviewMode, type CardKey, type OverviewCards } from "./overview";

// S-03: Home on the PC (Spec 16 sections 13.1, 18.3): a line of figures (live accounts, paper, jobs, unread alerts), the
// live accounts beside the latest runs, and the ways into the other views. Each card is its own source. Halt on a live
// account asks first with the halt sheet of the app, which the screen's container draws.

export interface OverviewViewProps {
  cards: OverviewCards;
  /** `examples status` and the flow that Generate examples runs (S-35). */
  examples: ScreenState<ExamplesView>;
  examplesActions: ExamplesActions;
  onRetry: (card: CardKey | "all") => void;
  onRefresh: () => void;
  onOpen: (address: string) => void;
  /** A Halt button of a live account was pressed: the container asks. */
  onHaltAsk: (key: string) => void;
  /** Open Generate examples (`/examples`). */
  onGenerate: () => void;
  /** Where the Live accounts figure opens: Live (`/trading`), or the account center while Live is not built. */
  liveAddress?: string | undefined;
  /** Whether the app has a screen at this address; a shortcut to a view not built yet is left out. */
  exists?: ((address: string) => boolean) | undefined;
}

export function OverviewView(props: OverviewViewProps) {
  const { examples, examplesActions, onOpen, onRetry, onRefresh, onGenerate } = props;
  const mode = overviewMode(props.cards, examples);
  const cards = mode === "loading" ? loadingCards(anySlow(props.cards) || examples.slow) : props.cards;
  const at = cards.counts.fetched_at ?? cards.recent.fetched_at ?? cards.paper.fetched_at;
  const model = examples.data;
  const retry = (key: CardKey) => () => onRetry(key);

  let body: ReactNode;
  if (mode === "error") {
    const error = firstError(cards);
    body = error ? <ErrorNotice title="Home did not load" error={error} onRetry={() => onRetry("all")} /> : null;
  } else if (mode === "empty") {
    body = (
      <>
        {model ? <ExamplesStatus examples={model} actions={examplesActions} /> : null}
        <Empty onGenerate={onGenerate} disabled={model ? !canGenerate(model) : false} />
      </>
    );
  } else {
    const generate = model ? (model.status?.generated ? "none" : canGenerate(model) ? "on" : "off") : "none";
    body = (
      <>
        {model ? <ExamplesStatus examples={model} actions={examplesActions} /> : null}
        <Figures cards={cards} liveAddress={props.liveAddress ?? "/trading"} onOpen={onOpen} onShowJobs={examplesActions.onShowJobs} onRetry={onRetry} />
        <Grid min={360} gap={3}>
          <LiveCard state={cards.live} onRetry={retry("live")} onOpen={onOpen} onHalt={props.onHaltAsk} says />
          <HomeRunsCard state={cards.recent} onRetry={retry("recent")} onOpen={onOpen} />
        </Grid>
        <ShortcutsCard onOpen={onOpen} onGenerate={onGenerate} generate={generate} exists={props.exists ?? (() => true)} />
      </>
    );
  }

  return (
    <Screen
      title="Home"
      large
      subtitle={at ? `As of ${formatDateTime(at)} UTC` : undefined}
      aside={
        mode === "cards" ? (
          <Button label="Refresh" icon="refresh" variant="secondary" size="sm" busy={CARDS.some((key) => cards[key].stale && !cards[key].error)} onPress={onRefresh} />
        ) : undefined
      }
    >
      {body}
    </Screen>
  );
}

/** Nothing here yet (Spec 16 section 18.3): the first thing to do, in the words of the spec. */
function Empty({ onGenerate, disabled }: { onGenerate: () => void; disabled: boolean }) {
  return (
    <Card padding={5}>
      <EmptyState icon="sparkles" title="Nothing here yet." action={disabled ? undefined : { label: "Generate examples", onPress: onGenerate }}>
        <Text tone="muted">
          Generate examples makes demo alphas, simulated data, runs and bots on this PC, so there is something to open. Nothing leaves this PC.
        </Text>
        <Text tone="muted">
          or run <Text variant="mono">vth data sample</Text>, then a backtest from Alpha Studio
        </Text>
      </EmptyState>
    </Card>
  );
}
