import { useEffect, useReducer, useState } from "react";
import { HaltSheet } from "../../components/halt/HaltSheet";
import type { AccountHead } from "../../design/contract/connectors";
import type { PaperSummary } from "../../design/contract/overview";
import type { TradingApi, TradingRows } from "../../design/contract/trading";
import { useResource } from "../shared/resource";
import { useBook } from "../trading-shared/useBook";
import { LiveHomeView, type LiveCard } from "./LiveHomeView";
import { fingerprint, largestPositions, latestOrders, newestAlerts, ordersToday, type LiveAlerts } from "./liveHome";

// The Live summary: the per-account reads of the trading views (`connectors accounts`, then each account's snapshot,
// orders and fills, never for an account that needs a sign-in), one `alerts list` and `paper status`, each card on its own state. A
// re-read that changes a card marks it Updated until Mark as seen; a halt answered here changes the row and marks nothing.

export interface LiveHomeProps {
  api: TradingApi;
  /** `alerts list --limit 50`, with the unread counted by severity. */
  alerts: (signal: AbortSignal) => Promise<LiveAlerts>;
  /** `paper status`, with the equity of the newest bars. */
  paper: () => Promise<PaperSummary>;
  now: () => string;
  navigate: (address: string) => void;
  /** The halt was answered: the top bar and Home learn it without a read of their own. */
  onHalted: (head: AccountHead) => void;
}

/** The snapshot for equity and positions, the orders and the fills for the orders of the day. */
const PARTS = { snapshot: true, orders: true, fills: true };
/** The alerts are read again as often as the shell reads their counts. */
export const ALERTS_MS = 15_000;
/** The paper session is read again this often: a bar it closed shows without a press. */
export const PAPER_MS = 15_000;

interface Marks {
  /** What each card showed when it was last seen settled. */
  shown: Partial<Record<LiveCard, string>>;
  updated: readonly LiveCard[];
}

type MarkAction = { type: "read"; card: LiveCard; print: string } | { type: "own"; card: LiveCard } | { type: "seen" };

function marksReducer(marks: Marks, action: MarkAction): Marks {
  if (action.type === "seen") {
    return { ...marks, updated: [] };
  }
  if (action.type === "own") {
    const shown = { ...marks.shown };
    delete shown[action.card];
    return { ...marks, shown };
  }
  const was = marks.shown[action.card];
  if (was === action.print) {
    return marks;
  }
  const changed = was !== undefined && !marks.updated.includes(action.card);
  return { shown: { ...marks.shown, [action.card]: action.print }, updated: changed ? [...marks.updated, action.card] : marks.updated };
}

/** What each card of the book shows, once no account is still being read: a first read that arrives account by account is not a change. */
function printsOf(rows: TradingRows | null, now: Date): Partial<Record<LiveCard, string>> {
  if (rows === null || rows.accounts.some((account) => account.read === "reading")) {
    return {};
  }
  return {
    accounts: fingerprint(rows.accounts.map((a) => [a.key, a.status, a.read, a.equity, a.open_orders, a.positions])),
    positions: fingerprint(largestPositions(rows.positions).map((p) => [p.account, p.symbol, p.qty, p.market_value])),
    orders: fingerprint([ordersToday(rows.orders, now), latestOrders(rows.orders).map((o) => [o.account, o.client_order_id, o.status, o.filled_qty])]),
  };
}

export function LiveHome({ api, alerts: readAlerts, paper: readPaper, now, navigate, onHalted }: LiveHomeProps) {
  const book = useBook(api, now, PARTS);
  const alerts = useResource(readAlerts, { now, refreshMs: ALERTS_MS, isEmpty: (data) => data.list.items.length === 0 });
  const paper = useResource(() => readPaper(), { now, refreshMs: PAPER_MS, isEmpty: (data) => data.state === "none" });
  const [asking, setAsking] = useState<string | null>(null);
  const [marks, mark] = useReducer(marksReducer, { shown: {}, updated: [] });

  const rows = book.state.data;
  const prints = printsOf(rows, new Date(now()));
  const alertsPrint = alerts.state.data ? fingerprint([alerts.state.data.list.unread, newestAlerts(alerts.state.data).map((a) => [a.id, a.read, a.count])]) : undefined;
  const paperPrint = paper.state.data ? fingerprint([paper.state.data.session_id, paper.state.data.state, paper.state.data.last_bar, paper.state.data.equity]) : undefined;
  const signature = JSON.stringify([prints, alertsPrint, paperPrint]);
  useEffect(() => {
    // JSON has no undefined: alerts or paper not read yet come back as null.
    const [cards, alert, session] = JSON.parse(signature) as [Partial<Record<LiveCard, string>>, string | null, string | null];
    for (const [card, print] of Object.entries(cards) as [LiveCard, string][]) {
      mark({ type: "read", card, print });
    }
    if (alert !== null) {
      mark({ type: "read", card: "alerts", print: alert });
    }
    if (session !== null) {
      mark({ type: "read", card: "paper", print: session });
    }
  }, [signature]);

  const asked = rows?.accounts.find((account) => account.key === asking) ?? null;
  return (
    <>
      <LiveHomeView
        book={book.state}
        alerts={alerts.state}
        paper={paper.state}
        updated={marks.updated}
        fills={book.changes.fills}
        onRetry={book.retry}
        onRetryAccount={book.reread}
        onRetryAlerts={alerts.retry}
        onRetryPaper={paper.retry}
        onRefresh={() => {
          book.refresh();
          alerts.refresh();
          paper.refresh();
        }}
        onSeen={() => mark({ type: "seen" })}
        onHalt={setAsking}
        onOpen={navigate}
      />
      {asking ? (
        <HaltSheet
          account={asking}
          environment={asked?.environment}
          onDone={(answer) => {
            setAsking(null);
            if (answer) {
              // The halt is the person's own change: the next settled read is what Accounts shows, not an update.
              mark({ type: "own", card: "accounts" });
              onHalted(answer);
            }
          }}
        />
      ) : null}
    </>
  );
}
