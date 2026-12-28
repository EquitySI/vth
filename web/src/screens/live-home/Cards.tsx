import type { Alert } from "../../design/contract/alerts";
import type { ScreenState } from "../../design/contract/common";
import type { PaperSummary } from "../../design/contract/overview";
import type { TradingAccount, TradingOrder, TradingPosition, TradingRows } from "../../design/contract/trading";
import { Badge, Button, DenseTable, RowList, Stack, StatusChip, Text, ViewSpark, type BarStat, type DenseColumn, type StatusTone } from "../../design/primitives";
import { orderStatusWords } from "../account-detail/format";
import { SEVERITY_ICON, SEVERITY_TONE, SEVERITY_WORD } from "../alerts/format";
import { ModeBadge, StatusBadge } from "../connectors/badges";
import { CardFrame } from "../overview/CardFrame";
import { PAPER_STATE } from "../overview/Cards";
import { OpenLink, Strip, figure, opens } from "../research-home/parts";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatMoney, formatPercent } from "../shared/format";
import { NOT_YET, NOT_YET_WHY, amount, sideWord, withCurrency } from "../trading-shared/words";
import { accountCounts, accountsNote, newestAlerts, ordersToday, ordersTotal, severityNote, type LiveAlerts } from "./liveHome";

// The strip and the cards of the Live summary. Each card says what failed on its own and has its own Try again; a row
// opens the view that has the rest of it. Profit figures read "Not available yet": no command gives them.

interface CardProps<T> {
  state: ScreenState<T>;
  onRetry: () => void;
  onOpen: (address: string) => void;
  updated?: boolean | undefined;
}

/** Where a paper session is: the runs of the research area, narrowed to paper. */
export const PAPER_ADDRESS = "/research/runs?kind=paper";

const accountAddress = (key: string) => `/live/accounts?account=${encodeURIComponent(key)}`;

// --- the strip --------------------------------------------------------------------------------------------------------

/** Five figures that each open the view with the rest. A source that failed shows "-"; its card says why. */
export function LiveStrip({ book, paper, alerts, now, onOpen }: { book: ScreenState<TradingRows>; paper: ScreenState<PaperSummary>; alerts: ScreenState<LiveAlerts>; now: Date; onOpen: (address: string) => void }) {
  const items: BarStat[] = [
    opens(
      figure("Accounts", book, (rows) => {
        const note = accountsNote(rows.accounts);
        return { value: formatCount(rows.accounts.length), ...(note ? { note } : {}), ...(accountCounts(rows.accounts).halted > 0 ? { tone: "danger" as const } : {}) };
      }),
      onOpen,
      "/live/accounts",
      "Open Accounts",
    ),
    opens(
      figure("Paper", paper, (session) => ({
        value: PAPER_STATE[session.state].label,
        ...(session.state === "none" ? {} : { note: `equity ${formatMoney(session.equity)}, drawdown ${formatPercent(session.drawdown)}` }),
      })),
      onOpen,
      PAPER_ADDRESS,
      "Open Paper",
    ),
    opens(
      figure("Open positions", book, (rows) => ({ value: formatCount(rows.positions.length), note: `Notional total: ${NOT_YET}` })),
      onOpen,
      "/trading/positions",
      "Open Positions",
    ),
    opens(
      figure("Orders today", book, (rows) => {
        const today = ordersToday(rows.orders, now);
        return {
          value: formatCount(ordersTotal(today)),
          note: `${formatCount(today.filled)} filled, ${formatCount(today.open)} open, ${formatCount(today.rejected)} rejected`,
          ...(today.rejected > 0 ? { tone: "danger" as const } : {}),
        };
      }),
      onOpen,
      "/trading/orders",
      "Open Orders",
    ),
    opens(
      figure("Alerts unread", alerts, (data) => {
        const note = severityNote(data);
        return { value: formatCount(data.list.unread), ...(note ? { note } : {}), ...(data.list.worst === "critical" ? { tone: "danger" as const } : {}) };
      }),
      onOpen,
      "/alerts",
      "Open Alerts",
    ),
  ];
  return <Strip label="Live now" items={items} />;
}

// --- what an account's row says -------------------------------------------------------------------------------------

/** What stands in a figure's place when the account has none: why it has none. */
function gap(account: TradingAccount): string | null {
  if (account.status === "unavailable") {
    return "Its connector is not installed";
  }
  if (account.read === "not_read") {
    return "Sign in on the PC";
  }
  if (account.read === "failed") {
    return account.error?.message ?? "The read failed.";
  }
  return account.read === "reading" ? "Reading..." : null;
}

/** Halt on an account that is not halted yet, and Retry where its read failed. */
function Actions({ account, onHaltAsk, onRetryAccount }: { account: TradingAccount; onHaltAsk: (key: string) => void; onRetryAccount: (key: string) => void }) {
  return (
    <Stack direction="row">
      {account.read === "failed" ? <Button variant="secondary" size="sm" label="Retry" context={account.key} onPress={() => onRetryAccount(account.key)} /> : null}
      {account.status === "halted" ? (
        <Text size="sm" tone="muted">Resume in the account, on the PC</Text>
      ) : (
        <Button variant="danger" size="sm" icon="halt" label="Halt" context={account.key} popup="dialog" onPress={() => onHaltAsk(account.key)} />
      )}
    </Stack>
  );
}

// --- accounts ---------------------------------------------------------------------------------------------------------

export interface AccountsCardProps extends CardProps<TradingRows> {
  onRetryAccount: (key: string) => void;
  onHalt: (key: string) => void;
}

/** Every account across the page: its money, its state, its equity, the day's P&L and Halt on each one not halted yet. */
export function AccountsCard({ state, onRetry, onOpen, updated, onRetryAccount, onHalt }: AccountsCardProps) {
  const columns: DenseColumn<TradingAccount>[] = [
    { key: "account", header: "Account", primary: true, clip: true, share: 24, full: (a) => a.key, cell: (a) => a.key },
    { key: "money", header: "Money", share: 10, cell: (a) => <ModeBadge environment={a.environment} /> },
    { key: "state", header: "State", share: 16, cell: (a) => <StatusBadge status={a.status} /> },
    {
      key: "equity",
      header: "Equity",
      align: "end",
      clip: true,
      share: 18,
      full: (a) => gap(a) ?? withCurrency(a.equity, a.currency),
      cell: (a) => {
        const why = gap(a);
        return why ? <Text size="sm" tone={a.read === "failed" ? "danger" : "muted"}>{why}</Text> : <Text variant="number">{withCurrency(a.equity, a.currency)}</Text>;
      },
    },
    {
      key: "pnl",
      header: "Day P&L",
      means: "profit or loss today",
      hint: NOT_YET_WHY,
      align: "end",
      drop: 1,
      share: 14,
      cell: () => <Text size="sm" tone="muted">{NOT_YET}</Text>,
    },
    { key: "halt", header: "Action", control: true, share: 18, cell: (a) => <Actions account={a} onHaltAsk={onHalt} onRetryAccount={onRetryAccount} /> },
  ];
  return (
    <CardFrame
      title="Accounts"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "table", rows: 3 }}
      actions={<OpenLink context="Accounts" address="/live/accounts" onOpen={onOpen} />}
    >
      {(rows) => (
        <DenseTable label="Accounts" columns={columns} rows={rows.accounts} rowKey={(a) => a.key} onOpen={(a) => onOpen(accountAddress(a.key))} openLabel={(a) => `Open ${a.key}`} />
      )}
    </CardFrame>
  );
}

// --- positions --------------------------------------------------------------------------------------------------------

/** The five largest positions by notional; Open has the rest. A position's prices carry no currency: the venue names none. */
export function PositionsCard({ state, onRetry, onOpen, updated }: CardProps<TradingPosition[]>) {
  const columns: DenseColumn<TradingPosition>[] = [
    { key: "symbol", header: "Symbol", primary: true, share: 24, cell: (p) => p.symbol },
    { key: "account", header: "Account", clip: true, drop: 1, share: 32, full: (p) => p.account, cell: (p) => <Text size="sm">{p.account}</Text> },
    { key: "notional", header: "Notional", hint: "Quantity times mark price, as the venue gives it", align: "end", share: 22, cell: (p) => <Text variant="number">{amount(p.market_value)}</Text> },
    { key: "pnl", header: "P&L", means: "profit or loss", hint: NOT_YET_WHY, align: "end", share: 22, cell: () => <Text size="sm" tone="muted">{NOT_YET}</Text> },
  ];
  return (
    <CardFrame
      title="Positions"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "table", rows: 3 }}
      actions={<OpenLink context="Positions" address="/trading/positions" onOpen={onOpen} />}
      empty={<Text tone="muted">No open positions. What the accounts hold shows here.</Text>}
    >
      {(positions) => (
        <DenseTable
          label="Largest positions"
          columns={columns}
          rows={positions}
          rowKey={(p) => `${p.account}/${p.symbol}`}
          onOpen={() => onOpen("/trading/positions")}
          openLabel={(p) => `Open positions, ${p.symbol} of ${p.account}`}
        />
      )}
    </CardFrame>
  );
}

// --- orders -----------------------------------------------------------------------------------------------------------

/** An order on the book is blue, a filled one green, a refused one red, a taken-back one grey. */
export function orderTone(order: TradingOrder): StatusTone {
  if (order.status === "FILLED") {
    return "success";
  }
  if (order.status === "REJECTED") {
    return "danger";
  }
  return order.open ? "info" : "muted";
}

export const orderText = (order: TradingOrder): string =>
  `${sideWord(order.side)} ${amount(order.qty)} ${order.symbol}${order.price ? ` at ${amount(order.price)}` : ""}`;

/** The five newest orders of the accounts read, with their status. */
export function OrdersCard({ state, onRetry, onOpen, updated }: CardProps<TradingOrder[]>) {
  const now = useNow();
  return (
    <CardFrame
      title="Latest orders"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={<OpenLink context="Orders" address="/trading/orders" onOpen={onOpen} />}
      empty={<Text tone="muted">No orders yet. The ones an account sends show here.</Text>}
    >
      {(orders) => (
        <RowList
          label="Latest orders"
          items={orders.map((order) => ({
            id: `${order.account}/${order.client_order_id}`,
            primary: (
              <Text weight="medium" nowrap>
                {orderText(order)}
              </Text>
            ),
            secondary: `${order.account}, ${formatAgo(order.updated_at, now)}`,
            trailing: <StatusChip label={orderStatusWords(order.status)} tone={orderTone(order)} />,
            onPress: () => onOpen("/trading/orders"),
            openLabel: `Open orders, ${order.symbol} of ${order.account}`,
          }))}
        />
      )}
    </CardFrame>
  );
}

// --- alerts -----------------------------------------------------------------------------------------------------------

/** The five newest alerts, read or not, each with its severity's icon and word. */
export function AlertsCard({ state, onRetry, onOpen, updated }: CardProps<LiveAlerts>) {
  const now = useNow();
  return (
    <CardFrame
      title="Alerts"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 4 }}
      actions={<OpenLink context="Alerts" address="/alerts" onOpen={onOpen} />}
      empty={<Text tone="muted">No alerts yet. What happens while you are away shows here.</Text>}
    >
      {(alerts) => (
        <RowList
          label="Newest alerts"
          items={newestAlerts(alerts).map((alert: Alert) => ({
            id: alert.id,
            primary: (
              <Stack direction="row" gap={2} align="center">
                <Badge label={SEVERITY_WORD[alert.severity]} tone={SEVERITY_TONE[alert.severity]} icon={SEVERITY_ICON[alert.severity]} quiet={alert.read} />
                <Text weight={alert.read ? "regular" : "medium"} nowrap>
                  {alert.subject}
                </Text>
              </Stack>
            ),
            secondary: `${alert.read ? "Read, " : ""}${formatAgo(alert.time, now)}`,
            onPress: () => onOpen(`/alerts?alert=${encodeURIComponent(alert.id)}`),
            openLabel: `Open alert ${alert.subject}`,
          }))}
        />
      )}
    </CardFrame>
  );
}

// --- paper ------------------------------------------------------------------------------------------------------------

/** The paper session: its state, its equity line (a pointer or the arrow keys read one bar) and how far it is below its peak. */
export function PaperCard({ state, onRetry, onOpen, updated }: CardProps<PaperSummary>) {
  return (
    <CardFrame
      title="Paper"
      state={state}
      onRetry={onRetry}
      updated={updated}
      skeleton={{ shape: "rows", rows: 3 }}
      actions={<OpenLink context="Paper" address={PAPER_ADDRESS} onOpen={onOpen} />}
      empty={<Text tone="muted">No paper session. Start one from a strategy or an alpha.</Text>}
    >
      {(paper) => (
        <Stack gap={2}>
          <Stack direction="row" gap={2} align="center" wrap>
            <Badge label={PAPER_STATE[paper.state].label} tone={PAPER_STATE[paper.state].tone} dot />
            <Text variant="mono">{paper.session_id ?? ""}</Text>
            {paper.alpha ? <Text tone="muted">{paper.alpha}</Text> : null}
          </Stack>
          {paper.curve && paper.curve.length > 1 ? <ViewSpark label="Equity" values={paper.curve} format={{ as: "money" }} tone="accent" /> : <Text>{`Equity ${formatMoney(paper.equity)}`}</Text>}
          <Text tone="muted" size="sm">{`Drawdown ${formatPercent(paper.drawdown)}`}</Text>
        </Stack>
      )}
    </CardFrame>
  );
}
