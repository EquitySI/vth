import type { ScreenState } from "../../design/contract/common";
import { Button, Dot, EmptyState, Grid, GroupList, Inline, Notice, Screen, Skeleton, StatBar, Stack, Text, type GroupRow } from "../../design/primitives";
import { ModeBadge, STATUS_WORD } from "../connectors/badges";
import { ACCOUNT_STATUS } from "../overview/Cards";
import { errorText } from "../overview/HaltSheet";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatClock, formatCount } from "../shared/format";
import { VersionLine } from "../switch-version/VersionLine";
import type { BookAccount } from "../trading-shared/useBook";
import type { HaltControls } from "../trading-shared/useHalt";
import { sideWord, sums, withCurrency } from "../trading-shared/words";

// S-43, Live on the phone and the tablet: one card for each account, read only but for Halt. The figures of a card are
// the account's own reads, so a card that is still reading or that failed says so without emptying the others
// (Spec 16 section 18.40). No figure of "today" is here: the CLI has no source for it.

export const RESUME = "Resume in the account, on the PC";
export const SIGN_IN = "Sign in on the PC";
export const ON_THE_PC = "Open this on the PC";

export interface TradingLiveViewProps {
  state: ScreenState<BookAccount[]>;
  halt: HaltControls;
  /** The account halted from here, until dismissed. */
  halted: string | null;
  onRetry: () => void;
  /** Read one account again: the Retry of a card whose read failed. */
  onReread: (key: string) => void;
  onAccounts: () => void;
  onOpen: (key: string) => void;
  onDismissHalted: () => void;
}

function lastOrder(account: BookAccount, now: Date): string {
  const last = account.last_order;
  return last ? `${sideWord(last.side)} ${last.symbol}, ${formatAgo(last.at, now)}` : EMPTY;
}

function Totals({ accounts }: { accounts: readonly BookAccount[] }) {
  const count = (status: BookAccount["status"]) => accounts.filter((account) => account.status === status).length;
  const live = accounts.filter((account) => account.environment === "LIVE");
  const total = (value: (account: BookAccount) => number | null) => accounts.reduce((sum, account) => sum + (value(account) ?? 0), 0);
  return (
    <StatBar
      label="Totals of all accounts"
      tiles
      items={[
        { label: "Trading", value: formatCount(count("live")), note: `of ${accounts.length}` },
        { label: "Ready", value: formatCount(count("ready")) },
        { label: "Halted", value: formatCount(count("halted")), tone: count("halted") > 0 ? "danger" : undefined },
        { label: "Needs sign-in", value: formatCount(count("needs_auth")) },
        { label: "Real money", value: sums(live, (account) => account.equity, (account) => account.currency) },
        { label: "Open orders", value: formatCount(total((account) => account.open_orders)) },
        { label: "Positions", value: formatCount(total((account) => account.positions)) },
      ]}
    />
  );
}

function Figure({ label, children }: { label: string; children: string }) {
  return (
    <Stack gap={1}>
      <Text size="xs" tone="muted">{label}</Text>
      <Text size="sm">{children}</Text>
    </Stack>
  );
}

/** What an account's own reads gave: its figures, or why it has none. */
function Figures({ account, now, onReread }: { account: BookAccount; now: Date; onReread: (key: string) => void }) {
  if (account.read === "not_read") {
    return <Text size="sm" tone="muted">{SIGN_IN}</Text>;
  }
  if (account.read === "failed" && account.error) {
    return (
      <Notice tone="danger" title={`${account.key} did not load`} action={{ label: "Retry", onPress: () => onReread(account.key) }}>
        {errorText(account.error)}
      </Notice>
    );
  }
  return (
    <Grid min={100} gap={2}>
      <Figure label="Equity">{account.read === "reading" && account.equity === null ? "Reading..." : withCurrency(account.equity, account.currency)}</Figure>
      <Figure label="Orders">{formatCount(account.open_orders)}</Figure>
      <Figure label="Positions">{formatCount(account.positions)}</Figure>
      <Figure label="Last order">{lastOrder(account, now)}</Figure>
    </Grid>
  );
}

function accountRow(account: BookAccount, now: Date, { halt, onOpen, onReread }: Pick<TradingLiveViewProps, "halt" | "onOpen" | "onReread">): GroupRow {
  const halted = account.status === "halted";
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
    action: halted ? undefined : <Button variant="danger" size="sm" icon="halt" label="Halt" context={account.key} popup="dialog" onPress={() => halt.ask(account.key)} />,
    below: (
      <Stack gap={2}>
        <VersionLine strategy={account.strategy} />
        <Figures account={account} now={now} onReread={onReread} />
        {halted ? <Text size="sm" tone="muted">{RESUME}</Text> : null}
      </Stack>
    ),
  };
}

export function TradingLiveView(props: TradingLiveViewProps) {
  const { state, halt, halted } = props;
  const now = useNow();
  const accounts = state.data;
  const at = state.fetched_at ? `Updated ${formatClock(state.fetched_at)} UTC` : undefined;
  let body;
  if (!accounts) {
    body =
      state.status === "error" ? (
        <Notice tone="danger" title="Live did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error ? errorText(state.error) : "The PC did not answer."}
        </Notice>
      ) : (
        <Skeleton label="Loading live" shape="grouped" rows={4} slow={state.slow} />
      );
  } else if (accounts.length === 0) {
    body = (
      <EmptyState icon="plug" title="No account yet">
        <Text tone="muted">Add a broker or an exchange on the PC first.</Text>
        <Button variant="link" label="Open Accounts" onPress={props.onAccounts} />
      </EmptyState>
    );
  } else {
    body = (
      <Stack gap={3}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="Could not refresh. These are old numbers." action={{ label: "Try again", onPress: props.onRetry }}>
            {errorText(state.error)}
          </Notice>
        ) : null}
        {halted ? (
          <Notice tone="warning" title={`${halted} is halted`} action={{ label: "Dismiss", onPress: props.onDismissHalted }}>
            {`New orders on it are refused. Its open orders stay on the book. ${RESUME}.`}
          </Notice>
        ) : null}
        <Totals accounts={accounts} />
        <GroupList label="Accounts" rows={accounts.map((account) => accountRow(account, now, props))} />
        <GroupList label="Orders, Positions and Logs" rows={[{ id: "pc", title: "Orders, Positions and Logs", second: ON_THE_PC }]} />
        {halt.sheet(accounts.find((account) => account.key === halt.model.key) ?? null)}
      </Stack>
    );
  }
  return (
    <Screen title="Live" large views subtitle={at}>
      {body}
    </Screen>
  );
}
