import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { PaperSummary } from "../../design/contract/overview";
import type { TradingRows } from "../../design/contract/trading";
import { Button, Card, EmptyState, Screen, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { AttentionCard } from "../overview/summary";
import { QuickActions, TwoColumns, UpdatedLine, type QuickAction } from "../research-home/parts";
import { useNow } from "../shared/clock";
import { formatDateTime } from "../shared/format";
import type { FillNote } from "../trading-shared/changes";
import { FillNotices } from "../trading-shared/FillNotices";
import { AccountsCard, AlertsCard, LiveStrip, OrdersCard, PAPER_ADDRESS, PaperCard, PositionsCard } from "./Cards";
import { cardOf, largestPositions, latestOrders, liveAttention, liveMode, type LiveAlerts } from "./liveHome";

// The Live summary (`/live` on the PC): a strip of five figures, Needs attention when something does, the accounts
// across the page with Halt, then the largest positions and the latest orders beside the newest alerts and the paper session. Halt asks first
// with the app's one halt sheet. While the main does not answer, Halt is off with the reason (the shell says why), and
// the header says the page runs on the main only.

export type LiveCard = "accounts" | "positions" | "orders" | "alerts" | "paper";

export const LIVE_TITLE: Record<LiveCard, string> = { accounts: "Accounts", positions: "Positions", orders: "Latest orders", alerts: "Alerts", paper: "Paper" };

export interface LiveHomeViewProps {
  book: ScreenState<TradingRows>;
  alerts: ScreenState<LiveAlerts>;
  paper: ScreenState<PaperSummary>;
  /** The cards a re-read changed while the page was open, until Mark as seen. */
  updated: readonly LiveCard[];
  /** The orders that filled more since their account was last read. */
  fills: readonly FillNote[];
  onRetry: () => void;
  onRetryAccount: (key: string) => void;
  onRetryAlerts: () => void;
  onRetryPaper: () => void;
  onRefresh: () => void;
  onSeen: () => void;
  onHalt: (key: string) => void;
  onOpen: (address: string) => void;
}

const ADD_CONNECTION = "/live/connectors?view=export";

const QUICK_ACTIONS: readonly QuickAction[] = [
  { label: "Start paper", icon: "play", address: PAPER_ADDRESS },
  { label: "Add connection", icon: "plus", address: ADD_CONNECTION },
];

export function LiveHomeView(props: LiveHomeViewProps) {
  const now = useNow();
  const { book, alerts, paper, updated, onOpen } = props;
  const mode = liveMode(book);
  const at = book.fetched_at ?? alerts.fetched_at;
  const marked = (card: LiveCard) => updated.includes(card);

  let body: ReactNode;
  if (mode === "error") {
    body = book.error ? <ErrorNotice title="Live did not load" error={book.error} onRetry={props.onRetry} /> : null;
  } else if (mode === "empty") {
    body = (
      <Card padding={5}>
        <EmptyState icon="zap" title="No accounts yet." action={{ label: "Add connection", onPress: () => onOpen(ADD_CONNECTION) }}>
          <Text tone="muted">A connection to a broker or an exchange gives this page its accounts, positions and orders. Paper runs without one.</Text>
        </EmptyState>
      </Card>
    );
  } else {
    const positions = cardOf(book, (rows) => largestPositions(rows.positions), (rows) => rows.length === 0);
    const orders = cardOf(book, (rows) => latestOrders(rows.orders), (rows) => rows.length === 0);
    body = (
      <>
        {updated.length > 0 ? <UpdatedLine names={updated.map((card) => LIVE_TITLE[card])} onSeen={props.onSeen} /> : null}
        <LiveStrip book={book} paper={paper} alerts={alerts} now={now} onOpen={onOpen} />
        <FillNotices fills={props.fills} />
        <AttentionCard items={liveAttention(book.data, alerts.data, now)} onOpen={onOpen} />
        <AccountsCard state={book} onRetry={props.onRetry} onOpen={onOpen} updated={marked("accounts")} onRetryAccount={props.onRetryAccount} onHalt={props.onHalt} />
        <TwoColumns
          left={
            <>
              <PositionsCard state={positions} onRetry={props.onRetry} onOpen={onOpen} updated={marked("positions")} />
              <OrdersCard state={orders} onRetry={props.onRetry} onOpen={onOpen} updated={marked("orders")} />
            </>
          }
          right={
            <>
              <AlertsCard state={alerts} onRetry={props.onRetryAlerts} onOpen={onOpen} updated={marked("alerts")} />
              <PaperCard state={paper} onRetry={props.onRetryPaper} onOpen={onOpen} updated={marked("paper")} />
            </>
          }
        />
      </>
    );
  }

  return (
    <Screen
      title="Live"
      large
      views
      subtitle={at ? `As of ${formatDateTime(at)} UTC` : undefined}
      aside={
        mode === "cards" ? (
          <QuickActions
            actions={QUICK_ACTIONS}
            onOpen={onOpen}
            extra={<Button label="Refresh" icon="refresh" iconOnly variant="ghost" size="sm" busy={book.stale && !book.error} onPress={props.onRefresh} />}
          />
        ) : undefined
      }
    >
      <Stack gap={3}>{body}</Stack>
    </Screen>
  );
}
