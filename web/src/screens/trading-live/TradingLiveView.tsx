import type { ScreenState } from "../../design/contract/common";
import type { Decimal } from "../../design/contract/common";
import type { TradingAccount, TradingRows } from "../../design/contract/trading";
import { Button, DenseTable, HintButton, Notice, StatBar, Stack, Text, type BarStat, type DenseColumn } from "../../design/primitives";
import { ModeBadge, StatusBadge } from "../connectors/badges";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount } from "../shared/format";
import { TradingPage } from "../trading-shared/Page";
import { NOT_ALL_READ, answered, dayLines, pnlTone, reasonWords, sideWord, signed, sumReason, sums, sumsText, wholeSums, withCurrency } from "../trading-shared/words";

// Live: one row an account, what it runs and holds, and Halt on every account that is not halted. Each account is read on
// its own: a row that is still being read says so, a row whose read failed says why and offers Retry, and an account that
// needs a sign-in is never read. No address opens this screen: `/live` is the Live summary (`live-home/`), whose Accounts
// card shares the row's figures and actions from here.

export interface TradingLiveViewProps {
  state: ScreenState<TradingRows>;
  /** The account halted from here, until dismissed. */
  halted: string | null;
  onRetry: () => void;
  /** Read one account again: the Retry of its row. */
  onRetryAccount: (key: string) => void;
  onAccounts: () => void;
  onOpen: (key: string) => void;
  onHaltAsk: (key: string) => void;
  onDismissHalted: () => void;
}

export const RESUME = "Resume in the account, on the PC";
const SIGN_IN = "Sign in on the PC";
const READING = "Reading...";

function runs(account: TradingAccount): string {
  const { active, pending } = account.strategy ?? { active: null, pending: null };
  const now = active ? `${active.name}@${active.version}` : "None";
  return pending?.name ? `${now}, then @${pending.version}` : now;
}

function lastOrder(account: TradingAccount, now: Date): string {
  const last = account.last_order;
  return last ? `${sideWord(last.side)} ${last.symbol}, ${formatAgo(last.at, now)}` : EMPTY;
}

/** What stands in a figure's place when the account has none: why it has none. */
export function gap(account: TradingAccount): string | null {
  if (account.status === "unavailable") {
    return "Its connector is not installed";
  }
  if (account.read === "not_read") {
    return SIGN_IN;
  }
  if (account.read === "failed") {
    return account.error?.message ?? "The read failed.";
  }
  return account.read === "reading" ? READING : null;
}

/** A profit or a loss: its sign and its tone, or a dash. Why there is no figure, and what else is to know of it (`lines`),
 * shows on hover and on focus, and is read out. */
export function PnlFigure({ value, why, currency = null, lines = [], strong }: { value: Decimal | null | undefined; why?: string | undefined; currency?: string | null | undefined; lines?: readonly string[] | undefined; strong?: boolean | undefined }) {
  const known = value ?? null;
  const said = [...(known === null ? [reasonWords(why)] : []), ...lines];
  const text = (
    <Text variant="number" tone={known === null ? "muted" : (pnlTone(known) ?? "default")} weight={strong ? "medium" : undefined}>
      {known === null ? EMPTY : `${signed(known)}${currency ? ` ${currency}` : ""}`}
    </Text>
  );
  return said.length === 0 ? text : <HintButton lines={said}>{text}</HintButton>;
}

/** The profit and loss of an account's trading day. Why an account gave no answer is in its Equity. */
export function DayPnl({ account }: { account: TradingAccount }) {
  const { day } = account;
  return gap(account) ? <PnlFigure value={null} why="not_read" /> : <PnlFigure value={day?.total_pnl} why={day?.unknown.total_pnl} currency={account.currency} lines={dayLines(day)} />;
}

/** The day of the live accounts as one figure for each currency, or why there is none. */
function profitToday(accounts: readonly TradingAccount[]): BarStat {
  const label = "Real profit today";
  const state = answered(accounts);
  if (state !== "all") {
    return state === "reading" ? { label, value: READING, loading: true } : { label, value: EMPTY, note: NOT_ALL_READ };
  }
  const totals = wholeSums(accounts, ({ day }) => ({ value: day?.total_pnl, why: day?.unknown.total_pnl }), (account) => account.currency);
  return { label, value: sumsText(totals, signed), note: sumReason(totals), tone: totals.length === 1 && totals[0]?.total && pnlTone(totals[0].total) === "danger" ? "danger" : undefined };
}

/** The sum of the counts that are known. */
const known = (accounts: readonly TradingAccount[], value: (account: TradingAccount) => number | null): number =>
  accounts.reduce((sum, account) => sum + (value(account) ?? 0), 0);

function Totals({ accounts }: { accounts: readonly TradingAccount[] }) {
  const count = (status: TradingAccount["status"]) => accounts.filter((account) => account.status === status).length;
  const live = accounts.filter((account) => account.environment === "LIVE");
  return (
    <StatBar
      label="Totals of all accounts"
      tiles
      items={[
        { label: "Trading", value: formatCount(count("live")), note: `of ${accounts.length}` },
        { label: "Ready", value: formatCount(count("ready")) },
        { label: "Halted", value: formatCount(count("halted")), tone: count("halted") > 0 ? "danger" : undefined },
        { label: "Needs sign-in", value: formatCount(count("needs_auth")) },
        { label: "Real money", value: sums(live, (a) => a.equity, (a) => a.currency) },
        profitToday(live),
        { label: "Open orders", value: formatCount(known(accounts, (a) => a.open_orders)) },
        { label: "Positions", value: formatCount(known(accounts, (a) => a.positions)) },
      ]}
    />
  );
}

function HaltButton({ account, onHaltAsk }: { account: TradingAccount; onHaltAsk: (key: string) => void }) {
  return <Button variant="danger" size="sm" icon="halt" label="Halt" context={account.key} popup="dialog" onPress={() => onHaltAsk(account.key)} />;
}

function RetryButton({ account, onRetryAccount }: { account: TradingAccount; onRetryAccount: (key: string) => void }) {
  return <Button variant="secondary" size="sm" label="Retry" context={account.key} onPress={() => onRetryAccount(account.key)} />;
}

export function Actions({ account, onHaltAsk, onRetryAccount }: { account: TradingAccount } & Pick<TradingLiveViewProps, "onHaltAsk" | "onRetryAccount">) {
  return (
    <Stack direction="row">
      {account.read === "failed" ? <RetryButton account={account} onRetryAccount={onRetryAccount} /> : null}
      {account.status === "halted" ? <Text size="sm" tone="muted">{RESUME}</Text> : <HaltButton account={account} onHaltAsk={onHaltAsk} />}
    </Stack>
  );
}

function Accounts({ accounts, onOpen, onHaltAsk, onRetryAccount }: { accounts: TradingAccount[] } & Pick<TradingLiveViewProps, "onOpen" | "onHaltAsk" | "onRetryAccount">) {
  const now = useNow();
  const columns: DenseColumn<TradingAccount>[] = [
    { key: "account", header: "Account", primary: true, clip: true, share: 18, full: (a) => a.key, cell: (a) => a.key },
    { key: "money", header: "Money", cell: (a) => <ModeBadge environment={a.environment} /> },
    { key: "state", header: "State", cell: (a) => <StatusBadge status={a.status} /> },
    { key: "runs", header: "Runs", drop: 2, clip: true, share: 16, full: runs, cell: (a) => <Text size="sm" tone={a.strategy?.active ? "default" : "muted"}>{runs(a)}</Text> },
    {
      key: "equity",
      header: "Equity",
      align: "end",
      clip: true,
      share: 16,
      full: (a) => gap(a) ?? withCurrency(a.equity, a.currency),
      cell: (a) => {
        const why = gap(a);
        return why ? (
          <Text size="sm" tone={a.read === "failed" ? "danger" : "muted"}>{why}</Text>
        ) : (
          <Text variant="number">{withCurrency(a.equity, a.currency)}</Text>
        );
      },
    },
    { key: "today", header: "Today", means: "profit or loss of the trading day", align: "end", drop: 1, control: true, cell: (a) => <DayPnl account={a} /> },
    { key: "orders", header: "Orders", means: "open orders", align: "end", drop: 1, cell: (a) => <Text variant="number">{formatCount(a.open_orders)}</Text> },
    { key: "positions", header: "Positions", align: "end", drop: 1, cell: (a) => <Text variant="number">{formatCount(a.positions)}</Text> },
    { key: "last", header: "Last order", drop: 1, cell: (a) => <Text size="sm" tone="muted">{lastOrder(a, now)}</Text> },
    { key: "halt", header: "Action", control: true, cell: (a) => <Actions account={a} onHaltAsk={onHaltAsk} onRetryAccount={onRetryAccount} /> },
  ];
  return <DenseTable label="Accounts" columns={columns} rows={accounts} rowKey={(a) => a.key} onOpen={(a) => onOpen(a.key)} openLabel={(a) => `Open ${a.key}`} />;
}

export function TradingLiveView(props: TradingLiveViewProps) {
  const { state, halted } = props;
  return (
    <TradingPage title="Live" state={state} onRetry={props.onRetry} onAccounts={props.onAccounts}>
      {(book) => (
        <Stack gap={3}>
          {halted ? (
            <Notice tone="warning" title={`${halted} is halted`} action={{ label: "Dismiss", onPress: props.onDismissHalted }}>
              {`New orders on it are refused. Its open orders stay on the book. ${RESUME}.`}
            </Notice>
          ) : null}
          <Totals accounts={book.accounts} />
          <Accounts accounts={book.accounts} onOpen={props.onOpen} onHaltAsk={props.onHaltAsk} onRetryAccount={props.onRetryAccount} />
        </Stack>
      )}
    </TradingPage>
  );
}
