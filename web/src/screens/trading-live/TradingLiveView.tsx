import type { ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingRows } from "../../design/contract/trading";
import { Button, DenseTable, Dot, Grid, GroupList, Inline, Notice, StatBar, Stack, Text, useDevice, type DenseColumn, type GroupRow } from "../../design/primitives";
import { ModeBadge, STATUS_WORD, StatusBadge } from "../connectors/badges";
import { ACCOUNT_STATUS } from "../overview/Cards";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount } from "../shared/format";
import { TradingPage } from "../trading-shared/Page";
import { sideWord, sums, withCurrency } from "../trading-shared/words";

// Live: one row an account, what it runs and holds, and Halt on every account that is not halted. Each account is read on
// its own: a row that is still being read says so, a row whose read failed says why and offers Retry, and an account that
// needs a sign-in is never read. The app draws the accounts as grouped rows, read only but for Halt; the PC's `/live` is the
// Live summary (`live-home/`), whose Accounts card shares the row's figures and actions from here.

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
  if (account.read === "not_read") {
    return SIGN_IN;
  }
  if (account.read === "failed") {
    return account.error?.message ?? "The read failed.";
  }
  return account.read === "reading" ? READING : null;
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

/** One account on the app as a grouped row: Halt beside the name, and under it every figure of the PC's row. */
function accountRow(account: TradingAccount, now: Date, { onOpen, onHaltAsk, onRetryAccount }: Pick<TradingLiveViewProps, "onOpen" | "onHaltAsk" | "onRetryAccount">): GroupRow {
  const halted = account.status === "halted";
  const why = gap(account);
  const figures = [
    { label: "Runs", value: runs(account) },
    { label: "Equity", value: why ?? withCurrency(account.equity, account.currency), words: true },
    { label: "Orders", value: formatCount(account.open_orders) },
    { label: "Positions", value: formatCount(account.positions) },
    { label: "Last order", value: lastOrder(account, now), words: true },
  ];
  return {
    id: account.key,
    title: account.key,
    mono: true,
    second: (
      <Inline>
        <Dot tone={ACCOUNT_STATUS[account.status].tone} label={STATUS_WORD[account.status]} />
        <ModeBadge environment={account.environment} />
      </Inline>
    ),
    onPress: () => onOpen(account.key),
    openLabel: `Open ${account.key}`,
    action: halted ? undefined : <HaltButton account={account} onHaltAsk={onHaltAsk} />,
    below: (
      <Stack gap={2}>
        <Grid min={100} gap={2}>
          {figures.map((figure) => (
            <Stack key={figure.label} gap={1}>
              <Text size="xs" tone="muted">{figure.label}</Text>
              <Text size="sm" variant={figure.words ? "body" : "number"}>{figure.value}</Text>
            </Stack>
          ))}
        </Grid>
        {account.read === "failed" ? (
          <Stack direction="row">
            <RetryButton account={account} onRetryAccount={onRetryAccount} />
          </Stack>
        ) : null}
        {halted ? <Text size="sm" tone="muted">{RESUME}</Text> : null}
      </Stack>
    ),
  };
}

function Accounts({ accounts, onOpen, onHaltAsk, onRetryAccount }: { accounts: TradingAccount[] } & Pick<TradingLiveViewProps, "onOpen" | "onHaltAsk" | "onRetryAccount">) {
  const { platform } = useDevice();
  const now = useNow();
  if (platform === "app") {
    return <GroupList label="Accounts" rows={accounts.map((account) => accountRow(account, now, { onOpen, onHaltAsk, onRetryAccount }))} />;
  }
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
