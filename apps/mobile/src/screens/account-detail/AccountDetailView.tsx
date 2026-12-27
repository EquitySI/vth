import { needsSignIn } from "../../api/live";
import type {
  AccountFill,
  AccountHead,
  AccountPosition,
  AccountSnapshot,
  DoctorCheck,
  DriftReport,
  OpenOrder,
} from "../../design/contract/connectors";
import { Badge, Button, Card, Divider, EmptyState, Grid, Heading, KeyValue, Notice, Screen, Skeleton, Stack, Stat, Table, Text, type DotTone } from "../../design/primitives";
import { ModeBadge, STATUS_WORD, modeWords } from "../trading-shared/badges";
import { limitLines } from "../trading-shared/words";
import { errorText } from "../shared/refresh";
import { useNow } from "../shared/clock";
import { formatAgo, formatClock, formatDateTime, plural } from "../shared/format";
import { VersionLine } from "../switch-version/VersionLine";
import type { HaltControls } from "../trading-shared/useHalt";
import { sumDecimals } from "../trading-shared/words";
import { Block } from "./Block";
import { DRIFT_WORDS, amount, bps, checkLabel, failedChecks, feeText, fillRate, filledOf, hasGap, orderStatusWords, sentOf, sideWord } from "./format";
import { FILLS_PAGE, hasMoreFills, type AccountBlocks, type BlockName } from "./screen";

// S-19 on the phone and the tablet: Account detail with Halt (Spec 16 section 18.19). A pure view of six ScreenStates, one
// for the account and one for each block that loads on its own. Halt is the one write, through the sheet Home and Live
// open too. Resuming, enabling trading, the limits, a new order and switching the version are the PC's.

export interface AccountDetailViewProps {
  accountKey: string;
  blocks: AccountBlocks;
  halt: HaltControls;
  /** How many fills are asked for: "Show more" adds a page. */
  fillRows: number;
  /** The fills that came while the page was open, newest first. */
  fresh: readonly AccountFill[];
  /** The way back to the list, when the list is not beside the account. */
  onBack?: (() => void) | undefined;
  onRetry: (block: BlockName | "head") => void;
  onMoreFills: () => void;
}

/** The account's state as the app's dot, under the large title. */
const DOT: Record<AccountHead["status"], DotTone> = { live: "success", ready: "info", halted: "danger", needs_auth: "warning" };

/** The newest fills that get a notice of their own; every new one is marked in the list. */
const NOTES = 3;

export const SIGN_IN_ON_PC = "Sign in on the PC";

function Positions({ snapshot }: { snapshot: AccountSnapshot }) {
  if (snapshot.positions.length === 0) {
    return <Text tone="muted">No open positions. The account holds cash only.</Text>;
  }
  return (
    <Table
      label="Positions"
      dense
      rows={snapshot.positions}
      rowKey={(position) => position.symbol}
      columns={[
        { key: "symbol", header: "Symbol", primary: true, cell: (position: AccountPosition) => <Text weight="medium">{position.symbol}</Text> },
        { key: "qty", header: "Quantity", align: "end", cell: (position) => <Text variant="number">{amount(position.qty)}</Text> },
        { key: "avg", header: "Average price", align: "end", cell: (position) => <Text variant="number">{amount(position.avg_price)}</Text> },
        { key: "mark", header: "Market price", align: "end", cell: (position) => <Text variant="number">{amount(position.market_price)}</Text> },
        { key: "value", header: `Value (${snapshot.currency})`, align: "end", cell: (position) => <Text variant="number">{amount(position.market_value)}</Text> },
      ]}
    />
  );
}

function Balances({ snapshot }: { snapshot: AccountSnapshot }) {
  const { currency } = snapshot;
  const held = sumDecimals(snapshot.positions.map((position) => position.market_value));
  return (
    <Grid min={170} gap={3} fit>
      <Stat label="Cash" value={amount(snapshot.cash, currency)} />
      <Stat
        label="Equity"
        value={amount(snapshot.equity, currency)}
        note={snapshot.positions.length === 0 || held === null ? "Cash only" : `${amount(held)} in ${plural(snapshot.positions.length, "position")}`}
      />
      <Stat label="Buying power" value={amount(snapshot.buying_power, currency)} note="For new orders" />
    </Grid>
  );
}

function OpenOrders({ orders }: { orders: OpenOrder[] }) {
  if (orders.length === 0) {
    return <Text tone="muted">No open orders. Nothing is waiting on the book.</Text>;
  }
  return (
    <Table
      label="Open orders"
      dense
      rows={orders}
      rowKey={(order) => order.client_order_id}
      columns={[
        {
          key: "symbol",
          header: "Symbol",
          primary: true,
          cell: (order: OpenOrder) => (
            <Stack direction="row" gap={2} align="baseline" wrap>
              <Text weight="medium">{order.symbol}</Text>
              <Text size="sm" tone="muted">{sideWord(order.side)}</Text>
            </Stack>
          ),
        },
        { key: "type", header: "Type", cell: (order) => <Text size="sm">{order.type === "LIMIT" ? "Limit" : "Market"}</Text> },
        { key: "qty", header: "Filled of quantity", align: "end", cell: (order) => <Text variant="number">{filledOf(order)}</Text> },
        { key: "limit", header: "Limit price", align: "end", cell: (order) => <Text variant="number">{amount(order.limit_price)}</Text> },
        { key: "status", header: "Status", cell: (order) => <Stack direction="row"><Badge label={orderStatusWords(order.status)} tone={order.status === "NEW" ? "muted" : "info"} /></Stack> },
        { key: "order", header: "Client order id", cell: (order) => <Text variant="mono" tone="muted">{order.client_order_id}</Text> },
      ]}
    />
  );
}

function Fills({ fills, fresh }: { fills: AccountFill[]; fresh: ReadonlySet<string> }) {
  if (fills.length === 0) {
    return <Text tone="muted">No fills yet. Orders that fill on the venue appear here.</Text>;
  }
  return (
    <Table
      label="Fills"
      dense
      rows={fills}
      rowKey={(fill) => fill.fill_id}
      columns={[
        {
          key: "symbol",
          header: "Symbol",
          primary: true,
          cell: (fill: AccountFill) => (
            <Stack direction="row" gap={2} align="baseline" wrap>
              <Text weight="medium">{fill.symbol}</Text>
              <Text size="sm" tone="muted">{sideWord(fill.side)}</Text>
              {fresh.has(fill.fill_id) ? <Badge label="New" tone="info" announce /> : null}
            </Stack>
          ),
        },
        { key: "qty", header: "Quantity", align: "end", cell: (fill) => <Text variant="number">{amount(fill.qty)}</Text> },
        { key: "price", header: "Price", align: "end", cell: (fill) => <Text variant="number">{amount(fill.price)}</Text> },
        { key: "fee", header: "Fee", align: "end", cell: (fill) => <Text tone="muted">{feeText(fill)}</Text> },
        { key: "at", header: "Time (UTC)", cell: (fill) => <Text size="sm" tone="muted" nowrap>{formatDateTime(fill.at)}</Text> },
        { key: "order", header: "Client order id", cell: (fill) => <Text variant="mono" tone="muted">{fill.client_order_id}</Text> },
      ]}
    />
  );
}

function Doctor({ checks }: { checks: DoctorCheck[] }) {
  return (
    <Stack gap={3}>
      {checks.map((check) => (
        <Stack key={check.name} gap={0}>
          <Stack direction="row" gap={2} align="center" wrap>
            <Text weight="medium">{checkLabel(check)}</Text>
            {check.ok ? <Badge label="Passed" tone="success" icon="check" /> : <Badge label="Failed" tone="danger" icon="alert" />}
          </Stack>
          <Text size="sm" tone="muted">{check.detail}</Text>
          {check.ok ? null : <Text size="sm">{check.fix}</Text>}
        </Stack>
      ))}
    </Stack>
  );
}

function Drift({ drift }: { drift: DriftReport | null }) {
  if (drift === null) {
    return <Text tone="muted">No drift report yet for this account. It appears once the account has sent orders.</Text>;
  }
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Badge
          label={DRIFT_WORDS[drift.alert]}
          tone={drift.alert === "ok" ? "success" : drift.alert === "alert" ? "danger" : "muted"}
          icon={drift.alert === "ok" ? "check" : drift.alert === "alert" ? "alert" : "info"}
        />
        <Text size="sm" tone="muted">{`${sentOf(drift)} orders sent`}</Text>
      </Stack>
      <KeyValue
        columns={1}
        items={[
          { label: "Weighted drift", value: bps(drift.weighted_bps) },
          { label: "Fill rate", value: fillRate(drift.fill_rate) },
        ]}
      />
      {hasGap(drift) && drift.reason ? <Text size="sm" tone="muted">{`Shown as - because: ${drift.reason}`}</Text> : null}
    </Stack>
  );
}

function SignInOnPc({ account }: { account: AccountHead }) {
  return (
    <EmptyState icon="lock" title={SIGN_IN_ON_PC}>
      <Text tone="muted" align="center">
        {`${account.key} has no session, so its balances, open orders and fills cannot be read. Sign in at the PC; the keys are typed there and never pass through this app.`}
      </Text>
    </EmptyState>
  );
}

const activeVersion = (account: AccountHead): string | null =>
  account.strategy?.active ? `${account.strategy.active.name}@${account.strategy.active.version}` : null;

function Controls({ account, halt }: { account: AccountHead; halt: HaltControls }) {
  const version = activeVersion(account);
  if (account.halted) {
    return (
      <Stack gap={3}>
        <Text weight="medium">New orders on this account are refused until someone resumes it on the PC.</Text>
        {version ? <Text size="sm">{`Its version ${version} is stopped with it.`}</Text> : null}
        <Text tone="muted" size="sm">Orders that were already open stay on the book. Cancelling them at the PC still works.</Text>
        <Text tone="muted" size="sm">{`To resume it, open Accounts at the PC, choose ${account.key} and press Resume.`}</Text>
      </Stack>
    );
  }
  return (
    <Stack gap={3}>
      <Text>
        {account.environment === "LIVE"
          ? "Halt stops new orders from this live account, which trades real money, until someone resumes it on the PC."
          : "Halt stops new orders from this sandbox account, which trades test money, until someone resumes it on the PC."}
        {version ? ` It stops its version ${version} too.` : ""}
      </Text>
      {account.session.present ? null : <Text size="sm" tone="muted">It has no session, so it sends no orders now. A halt still holds after the next sign-in.</Text>}
      <Button variant="danger" icon="halt" label="Halt account" context={account.key} popup="dialog" fill onPress={() => halt.ask(account.key)} />
      <Text tone="muted" size="sm">Resuming, enabling trading and changing the limits are done at the PC.</Text>
    </Stack>
  );
}

/** Halt while the account's own row is loading or did not load: it stops new orders, so it never waits for the screen. */
function HaltAnyway({ accountKey, halt }: { accountKey: string; halt: HaltControls }) {
  return (
    <Stack gap={2}>
      {halt.halted.has(accountKey) ? (
        <Notice tone="warning" title={`${accountKey} is halted`}>
          New orders on it are refused until someone resumes it on the PC.
        </Notice>
      ) : (
        <Button variant="danger" icon="halt" label="Halt account" context={accountKey} popup="dialog" fill onPress={() => halt.ask(accountKey)} />
      )}
    </Stack>
  );
}

function AccountCard({ account, halt }: { account: AccountHead; halt: HaltControls }) {
  const now = useNow();
  return (
    <Card title="Account" tone={account.halted ? "danger" : "default"}>
      <Stack gap={4}>
        <Stack direction="row" gap={2} align="center" wrap>
          <ModeBadge environment={account.environment} />
        </Stack>
        <KeyValue
          items={[
            { label: "Connector", value: account.connector_name },
            { label: "Mode", value: modeWords(account.environment) },
            { label: "Limits", value: limitLines(account).join(", ") },
            { label: "Signed in", value: account.session.present ? formatAgo(account.authenticated_at, now) : "Never" },
            { label: "Status changed", value: formatAgo(account.updated_at, now) },
          ]}
        />
        <Stack gap={1}>
          <Text size="sm" tone="muted">Strategy</Text>
          <VersionLine strategy={account.strategy} />
        </Stack>
        <Divider />
        <Controls account={account} halt={halt} />
      </Stack>
    </Card>
  );
}

export function AccountDetailView({ accountKey, blocks, halt, fillRows, fresh, onBack, onRetry, onMoreFills }: AccountDetailViewProps) {
  const { head } = blocks;
  const back = onBack ? { label: "Live", onPress: onBack } : undefined;
  if (head.status === "error" || (head.status !== "loading" && head.data === null)) {
    return (
      <Screen title={accountKey} large back={back}>
        <Notice tone="danger" title="The account did not load" action={{ label: "Try again", onPress: () => onRetry("head") }}>
          {head.error ? errorText(head.error) : "The account did not answer."}
        </Notice>
        <HaltAnyway accountKey={accountKey} halt={halt} />
        {halt.sheet(null)}
      </Screen>
    );
  }
  const account = head.data;
  const needsAuth = account !== null && needsSignIn(account);
  return (
    <Screen
      title={accountKey}
      subtitle={account ? `${account.connector_name}, ${modeWords(account.environment)}` : undefined}
      back={back}
      large
      status={account ? { tone: DOT[account.status], label: STATUS_WORD[account.status], announce: true } : undefined}
    >
      {head.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(head.fetched_at)} UTC`}</Text> : null}
      {head.stale && head.error ? (
        <Notice tone="warning" title="The account could not be refreshed" action={{ label: "Try again", onPress: () => onRetry("head") }}>
          {errorText(head.error)}
        </Notice>
      ) : null}
      {fresh.slice(0, NOTES).map((fill) => (
        <Notice key={fill.fill_id} tone="info" title={`${sideWord(fill.side)} order on ${fill.symbol} filled at ${amount(fill.price)}`}>
          {`${amount(fill.qty)} ${fill.symbol} filled. The orders and the balances were read again.`}
        </Notice>
      ))}
      {account ? (
        <AccountCard account={account} halt={halt} />
      ) : (
        <Card title="Account">
          <Stack gap={3}>
            <Skeleton label="Loading the account" slow={head.slow} shape="detail" rows={4} />
            <HaltAnyway accountKey={accountKey} halt={halt} />
          </Stack>
        </Card>
      )}
      {needsAuth && account ? (
        <Card title="Balances, orders and fills">
          <SignInOnPc account={account} />
        </Card>
      ) : (
        <>
          <Block
            title="Balances and positions"
            noun="the balances and positions"
            state={blocks.snapshot}
            shape="cards"
            onRetry={() => onRetry("snapshot")}
            actions={(snapshot) => <Text size="sm" tone="muted">{`As of ${formatClock(snapshot.at)} UTC`}</Text>}
          >
            {(snapshot) => (
              <Stack gap={4}>
                <Balances snapshot={snapshot} />
                <Heading level={3}>{`Positions (${snapshot.positions.length})`}</Heading>
                <Positions snapshot={snapshot} />
              </Stack>
            )}
          </Block>
          <Block
            title="Open orders"
            noun="the open orders"
            state={blocks.orders}
            shape="grouped"
            rows={3}
            onRetry={() => onRetry("orders")}
            actions={(orders) => (orders.length === 0 ? null : <Text size="sm" tone="muted">{plural(orders.length, "open order")}</Text>)}
          >
            {(orders) => <OpenOrders orders={orders} />}
          </Block>
          <Block
            title="Fills"
            noun="the fills"
            state={blocks.fills}
            shape="grouped"
            rows={5}
            onRetry={() => onRetry("fills")}
            actions={(fills) => (fills.length === 0 ? null : <Text size="sm" tone="muted">{`Newest ${plural(fills.length, "fill")}`}</Text>)}
          >
            {(fills) => (
              <Stack gap={3}>
                <Fills fills={fills} fresh={new Set(fresh.map((fill) => fill.fill_id))} />
                {hasMoreFills(fills, fillRows) ? (
                  <Stack direction="row" gap={2} wrap>
                    <Button variant="secondary" label={`Show ${FILLS_PAGE} more`} onPress={onMoreFills} />
                  </Stack>
                ) : null}
              </Stack>
            )}
          </Block>
        </>
      )}
      <Block
        title="Doctor"
        noun="the doctor's checks"
        state={blocks.doctor}
        shape="grouped"
        rows={4}
        onRetry={() => onRetry("doctor")}
        actions={(checks) => {
          const failed = failedChecks(checks);
          return failed > 0 ? <Badge label={`${failed} failed`} tone="danger" icon="alert" /> : <Badge label="All passed" tone="success" icon="check" />;
        }}
      >
        {(checks) => <Doctor checks={checks} />}
      </Block>
      {needsAuth ? null : (
        <Block title="Drift" noun="the drift" state={blocks.drift} shape="grouped" rows={3} onRetry={() => onRetry("drift")}>
          {(drift) => <Drift drift={drift} />}
        </Block>
      )}
      {halt.sheet(account)}
    </Screen>
  );
}
