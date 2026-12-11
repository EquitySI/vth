import type { ReactNode } from "react";
import { AlertBell, EmptyState, Screen, Stack, Text, useDevice } from "../../design/primitives";
import { formatDateTime } from "../shared/format";
import { HomeAccounts } from "../trading-shared/HomeAccounts";
import { AppGoTo, AppRuns } from "./AppHome";
import { bellOf } from "./alertsModel";
import { Figures } from "./Cards";
import { ErrorNotice } from "./ErrorNotice";
import { anySlow, firstError, loadingCards, overviewMode, type CardKey, type OverviewCards } from "./overview";

// S-03: Home on the phone and the tablet (Spec 16 sections 12.2, 18.3): three figures (live accounts, paper, unread
// alerts), the live accounts and the five latest runs as grouped lists, and the ways into the other views. The bell
// of the alerts is in a phone's header; a tablet has it at the bottom of the side rail. A live account has Halt
// beside its name (NEXT-52); Generate examples is the PC's: an empty PC says where to start.

export interface OverviewViewProps {
  cards: OverviewCards;
  onRetry: (card: CardKey | "all") => void;
  onOpen: (address: string) => void;
  /** The link to the PC is down: the bell is quiet, with its last count. The banner says why. */
  linkDown?: boolean | undefined;
}

export function OverviewView({ cards: loaded, onRetry, onOpen, linkDown = false }: OverviewViewProps) {
  const { widthClass } = useDevice();
  const mode = overviewMode(loaded);
  const cards = mode === "loading" ? loadingCards(anySlow(loaded)) : loaded;
  const at = cards.paper.fetched_at ?? cards.recent.fetched_at ?? cards.live.fetched_at;
  const retry = (key: CardKey) => () => onRetry(key);
  const bell = bellOf(cards.alerts, !linkDown);

  let body: ReactNode;
  if (mode === "error") {
    const error = firstError(cards);
    body = error ? <ErrorNotice title="Home did not load" error={error} onRetry={() => onRetry("all")} /> : null;
  } else if (mode === "empty") {
    body = (
      <EmptyState icon="home" title="Nothing here yet.">
        <Text tone="muted">On the PC, choose Generate examples.</Text>
      </EmptyState>
    );
  } else {
    body = (
      <Stack gap={3}>
        <Figures cards={cards} onOpen={onOpen} onRetry={onRetry} />
        <HomeAccounts state={cards.live} onRetry={retry("live")} onOpen={onOpen} says />
        <AppRuns state={cards.recent} onRetry={retry("recent")} onOpen={onOpen} />
        <AppGoTo onOpen={onOpen} />
      </Stack>
    );
  }

  return (
    <Screen
      title="Home"
      large
      subtitle={at ? `As of ${formatDateTime(at)} UTC` : undefined}
      // On a tablet the bell is at the bottom of the side rail (Spec 30 section 14.9), not in this header.
      aside={widthClass === "phone" && !bell.hidden ? <AlertBell round unread={bell.unread} worst={bell.worst} dimmed={bell.dimmed} onPress={() => onOpen("/alerts")} /> : undefined}
    >
      {body}
    </Screen>
  );
}
