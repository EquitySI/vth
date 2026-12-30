import type {
  AccountFill,
  AccountHead,
  AccountPosition,
  AccountSnapshot,
  DriftReport,
  OpenOrder,
} from "../../design/contract/connectors";
import type { AssignTarget } from "../../design/contract/strategies";
import type { ReactNode } from "react";
import {
  Badge,
  Button,
  Card,
  Columns,
  Dialog,
  Divider,
  Grid,
  Heading,
  HintButton,
  Icon,
  KeyValue,
  MetricStrip,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Stat,
  Table,
  Text,
  type Metric,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatClock, formatDateTime, plural } from "../shared/format";
import { PnlFigure } from "../trading-live/TradingLiveView";
import { NO_AVERAGE, dayLines, markLines, pnlTone, reasonWords, signed } from "../trading-shared/words";
import { ModeBadge, StatusBadge, modeWords } from "../connectors/badges";
import { limitLines } from "../connectors/format";
import { unavailableText } from "../connectors/RemoveAccount";
import { Block } from "./Block";
import { FillNotes } from "./FillNotes";
import { ConnectDialog } from "./ConnectDialog";
import { HealthBlock } from "./HealthBlock";
import { SignInOnPc } from "./SignInOnPc";
import { HistoryCard, StrategyCard } from "./StrategyBlocks";
import {
  DRIFT_WORDS,
  amount,
  bps,
  feeText,
  fillNotes,
  fillRate,
  filledOf,
  hasGap,
  marketValue,
  orderStatusWords,
  priceText,
  sentOf,
  sideWord,
} from "./format";
import { hasMoreFills, needsConnect, type AccountAction, type AccountBlocks, type AccountUi, type BlockName, type Live, type VersionBlocks } from "./screen";
import type { ReadTime } from "./useFollow";

// S-19: Account detail with halt (Spec 16 section 18.19). A pure view of six ScreenStates, one for the
// account and one for each block that loads on its own. Enabling trading and the limits are set at the
// PC's terminal and are not part of this screen's calls.

export interface AccountDetailViewProps {
  accountKey: string;
  blocks: AccountBlocks;
  /** When what is shown was read; null until the account has answered. */
  time: ReadTime | null;
  ui: AccountUi;
  live: Live;
  /** The way back to the list. */
  onBack?: (() => void) | undefined;
  onRetry: (block: BlockName | "head") => void;
  onMoreFills: () => void;
  onAsk: (action: AccountAction) => void;
  onCancel: () => void;
  onConfirm: () => void;
  /** Opens the order ticket (S-20) beside the account; left out, no button is drawn. */
  onNewOrder?: (() => void) | undefined;
  /** Opens the sign-in dialog, the venue's own steps typed there; left out, the page says where to sign in. */
  onSignIn?: (() => void) | undefined;
  /** Removes the account; offered only when no installed connector serves it. */
  onRemove?: (() => void) | undefined;
  /** Connect (left out, no button is drawn): logs in with the stored credentials; the code it asks for; the
   * health check. */
  onConnect?: (() => void) | undefined;
  onWay?: ((way: string) => void) | undefined;
  onCode?: ((value: string) => void) | undefined;
  onResend?: (() => void) | undefined;
  onVerify?: (() => void) | undefined;
  onCloseConnect?: (() => void) | undefined;
  onRunHealth?: (() => void) | undefined;
  /** The version's history, members and choices: the Strategy blocks are drawn with them and `onSwitch`. */
  versions?: VersionBlocks | undefined;
  /** Opens the switch dialog for a target: "NAME@V", "rollback" or "none". */
  onSwitch?: ((target: AssignTarget) => void) | undefined;
  onOpenStrategy?: ((name: string, version: number) => void) | undefined;
  /** The Halt sheet over the account (`components/halt`), drawn while a halt is asked. */
  dialog?: ReactNode | undefined;
  /** The Run section (what the account runs, `live slot`): given, it takes the Strategy block's place. */
  run?: ReactNode | undefined;
  /** The card of the live session, under the account card; only a demo account has one. */
  session?: ReactNode | undefined;
}

/** The venue's price; its hint says when it was read, or why there is none. */
function Mark({ position }: { position: AccountPosition }) {
  const price = <Text variant="number">{amount(position.market_price)}</Text>;
  const lines = markLines(position);
  return lines.length === 0 ? price : <HintButton lines={lines}>{price}</HintButton>;
}

/** The figures of Spec 33 section 10.3: each known, or a dash that says why when it is asked. */
function ProfitAndLoss({ snapshot }: { snapshot: AccountSnapshot }) {
  const { currency, day, totals } = snapshot;
  const reason = (value: string | null | undefined, why: string | undefined) => (value == null ? reasonWords(why) : undefined);
  const profit = (label: string, value: string | null | undefined, why: string | undefined, hint?: string): Metric => ({
    label,
    value: value == null ? EMPTY : `${signed(value)} ${currency}`,
    tone: value == null ? "muted" : pnlTone(value),
    hint,
    reason: reason(value, why),
  });
  const today = dayLines(day).join(". ") || undefined;
  return (
    <MetricStrip
      label="Profit and loss"
      plain
      line
      items={[
        profit("Unrealized P&L", totals?.unrealized_pnl, totals?.unknown.unrealized_pnl, "Profit or loss on what is still held"),
        profit("Realized P&L (day)", day?.realized_pnl, day?.unknown.realized_pnl, today),
        profit("Day P&L", day?.total_pnl, day?.unknown.total_pnl, today),
        { label: "Notional total", value: amount(totals?.notional, currency), hint: "The size of every position, long or short", reason: reason(totals?.notional, totals?.unknown.notional) },
      ]}
    />
  );
}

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
        { key: "avg", header: "Average price", align: "end", cell: (position) => (position.average_source === null ? <Text size="sm" tone="muted">{NO_AVERAGE}</Text> : <Text variant="number">{amount(position.avg_price)}</Text>) },
        { key: "mark", header: "Market price", align: "end", cell: (position) => <Mark position={position} /> },
        { key: "value", header: `Value (${snapshot.currency})`, align: "end", cell: (position) => <Text variant="number">{amount(position.market_value)}</Text> },
        {
          key: "pnl",
          header: `P&L (${snapshot.currency})`,
          hint: "Profit or loss on what is still held",
          align: "end",
          cell: (position) => <PnlFigure value={position.unrealized_pnl} why={position.unknown?.unrealized_pnl} />,
        },
      ]}
    />
  );
}

function Balances({ snapshot }: { snapshot: AccountSnapshot }) {
  const { currency } = snapshot;
  return (
    <Grid min={170} gap={3}>
      <Stat label="Cash" value={amount(snapshot.cash, currency)} />
      <Stat
        label="Equity"
        value={amount(snapshot.equity, currency)}
        note={snapshot.positions.length === 0 ? "Cash only" : `${amount(marketValue(snapshot.positions))} in ${plural(snapshot.positions.length, "position")}`}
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
        {
          key: "status",
          header: "Status",
          cell: (order) => (
            <Stack direction="row">
              <Badge label={orderStatusWords(order.status)} tone={order.status === "NEW" ? "muted" : "info"} />
            </Stack>
          ),
        },
        { key: "order", header: "Client order id", cell: (order) => <Text variant="mono" tone="muted">{order.client_order_id}</Text> },
        { key: "updated", header: "Updated", optional: true, cell: (order) => <Text size="sm" tone="muted" nowrap>{formatClock(order.updated_at)}</Text> },
      ]}
    />
  );
}

function Fills({ fills, fresh }: { fills: AccountFill[]; fresh: readonly string[] }) {
  if (fills.length === 0) {
    return <Text tone="muted">No fills yet. Orders that fill on the venue appear here.</Text>;
  }
  return (
    <Table
      label="Fills"
      dense
      rows={fills}
      rowKey={(fill) => fill.fill_id}
      highlight={(fill) => fresh.includes(fill.fill_id)}
      columns={[
        {
          key: "symbol",
          header: "Symbol",
          primary: true,
          cell: (fill: AccountFill) => (
            <Stack direction="row" gap={2} align="baseline" wrap>
              <Text weight="medium">{fill.symbol}</Text>
              <Text size="sm" tone="muted">{sideWord(fill.side)}</Text>
              {fresh.includes(fill.fill_id) ? <Badge label="New" tone="info" announce /> : null}
            </Stack>
          ),
        },
        { key: "qty", header: "Quantity", align: "end", cell: (fill) => <Text variant="number">{amount(fill.qty)}</Text> },
        { key: "price", header: "Price", align: "end", cell: (fill) => <Text variant="number">{priceText(fill)}</Text> },
        { key: "fee", header: "Fee", align: "end", cell: (fill) => <Text tone="muted">{feeText(fill)}</Text> },
        { key: "at", header: "Time (UTC)", cell: (fill) => <Text size="sm" tone="muted" nowrap>{formatDateTime(fill.at)}</Text> },
        { key: "order", header: "Client order id", cell: (fill) => <Text variant="mono" tone="muted">{fill.client_order_id}</Text> },
      ]}
    />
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

const activeVersion = (account: AccountHead): string | null =>
  account.strategy?.active ? `${account.strategy.active.name}@${account.strategy.active.version}` : null;

function Controls({
  account,
  ui,
  onAsk,
  onNewOrder,
}: {
  account: AccountHead;
  ui: AccountUi;
  onAsk: (action: AccountAction) => void;
  onNewOrder?: (() => void) | undefined;
}) {
  const halting = ui.sending === "halt";
  const resuming = ui.sending === "resume";
  const version = activeVersion(account);
  if (account.halted) {
    return (
      <Stack gap={3}>
        <Text weight="medium">New orders on this account are refused until someone resumes it on the PC.</Text>
        {version ? <Text size="sm">{`Its version ${version} is stopped with it.`}</Text> : null}
        <Text tone="muted" size="sm">Orders that were already open stay on the book. Cancelling them at the PC still works.</Text>
        <Stack direction="row" gap={2} wrap>
          <Button
            variant="secondary"
            icon="play"
            label={resuming ? "Resuming..." : "Resume"}
            context={account.key}
            busy={resuming}
            disabled={resuming}
            popup="dialog"
            onPress={() => onAsk("resume")}
          />
        </Stack>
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
      {account.session.present || account.unavailable ? null : (
        <Text size="sm" tone="muted">It has no session, so it sends no orders now. A halt still holds after the next sign-in.</Text>
      )}
      <Stack direction="row" gap={2} align="center" wrap>
        <Button
          variant="danger"
          icon="halt"
          label={halting ? "Halting..." : "Halt account"}
          context={account.key}
          busy={halting}
          disabled={halting || !account.can_halt}
          popup="dialog"
          onPress={() => onAsk("halt")}
        />
        {onNewOrder && account.session.present && !account.unavailable ? <Button variant="secondary" icon="plus" label="New order" context={account.key} popup="dialog" onPress={onNewOrder} /> : null}
      </Stack>
    </Stack>
  );
}

function AccountCard({
  account,
  ui,
  onAsk,
  onNewOrder,
  onRemove,
}: {
  account: AccountHead;
  ui: AccountUi;
  onAsk: (action: AccountAction) => void;
  onNewOrder?: (() => void) | undefined;
  onRemove?: (() => void) | undefined;
}) {
  const now = useNow();
  return (
    <Card title="Account" tone={account.halted ? "danger" : "default"}>
      <Stack gap={4}>
        <Stack direction="row" gap={2} align="center" wrap>
          <ModeBadge environment={account.environment} />
          <StatusBadge status={account.status} announce />
        </Stack>
        {account.unavailable ? (
          <Notice tone="warning" title="No installed connector serves this account" action={onRemove ? { label: "Remove", onPress: onRemove, variant: "secondary" } : undefined}>
            {unavailableText(account.unavailable)}
          </Notice>
        ) : null}
        <KeyValue
          columns="fit"
          items={[
            { label: "Connector", value: account.connector_name },
            { label: "Mode", value: modeWords(account.environment) },
            { label: "Limits", value: limitLines(account).join(", ") },
            { label: "Signed in", value: account.session.present ? formatAgo(account.authenticated_at, now) : "Never" },
            { label: "Status changed", value: formatAgo(account.updated_at, now) },
          ]}
        />
        <Divider />
        <Controls account={account} ui={ui} onAsk={onAsk} onNewOrder={onNewOrder} />
      </Stack>
    </Card>
  );
}

function HeadSkeleton({ slow }: { slow: boolean }) {
  return (
    <Card title="Account">
      <Skeleton label="Loading the account" slow={slow} shape="detail" rows={4} />
    </Card>
  );
}

/** The question before Resume. Halt has its own sheet (`components/halt`), the same on every page. */
function ResumeDialog({ account, onCancel, onConfirm }: { account: AccountHead | null; onCancel: () => void; onConfirm: () => void }) {
  const key = account?.key ?? "";
  return (
    <Dialog
      title={`Resume ${key}?`}
      icon="play"
      onClose={onCancel}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={onCancel} />
          <Button variant="primary" icon="play" label="Resume account" onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Text variant="mono" weight="medium">{key}</Text>
          {account ? <ModeBadge environment={account.environment} /> : null}
        </Stack>
        <Text>It can send new orders again, within its limits.</Text>
        <Text tone="muted" size="sm">
          {`${account?.environment === "LIVE" ? "This is a live account: real money. " : "This is a sandbox account: test money. "}Limits: ${account ? limitLines(account).join(", ") : ""}.`}
        </Text>
      </Stack>
    </Dialog>
  );
}

/** When the page was read. Values that could not be read again are never taken for new ones: other words, a mark and the
 * warning tone, read out once. The time of a round that went well is not read out: it moves every minute. */
function TimeLine({ time }: { time: ReadTime }) {
  if (!time.missed) {
    return <Text size="sm" tone="muted">{`Updated ${formatClock(time.at)} UTC`}</Text>;
  }
  return (
    <Stack direction="row" gap={1} align="center">
      <Text size="sm" tone="warning"><Icon name="alert" size={16} /></Text>
      <Text size="sm" tone="warning" announce>{`Could not update. Showing ${formatClock(time.at)} UTC`}</Text>
    </Stack>
  );
}

export function AccountDetailView(props: AccountDetailViewProps) {
  const { accountKey, blocks, time, ui, live, onBack, onRetry, onMoreFills, onAsk, onCancel, onConfirm, onNewOrder } = props;
  const { head } = blocks;
  const now = useNow();
  const back = onBack ? { label: "Accounts", onPress: onBack } : undefined;
  if (head.status === "error" || (head.status !== "loading" && head.data === null)) {
    return (
      <Screen title={accountKey} large back={back}>
        <Notice tone="danger" title="The account did not load" action={{ label: "Try again", onPress: () => onRetry("head") }}>
          {head.error?.message ?? "The account did not answer."}
        </Notice>
        {props.dialog}
      </Screen>
    );
  }
  const account = head.data;
  const unavailable = account?.unavailable ?? null;
  const needsAuth = account !== null && unavailable === null && !account.session.present;
  const connecting = ui.connect?.phase === "connecting";
  const connect = account !== null && unavailable === null && props.onConnect !== undefined && needsConnect(account, now);
  const aside =
    time || connect ? (
      <>
        {time ? <TimeLine time={time} /> : null}
        {connect && props.onConnect ? (
          <Button variant="primary" icon="plug" label={connecting ? "Connecting..." : "Connect"} context={accountKey} busy={connecting} disabled={connecting || ui.connect?.phase === "code"} onPress={props.onConnect} />
        ) : null}
      </>
    ) : undefined;
  return (
    <Screen
      title={accountKey}
      subtitle={account ? `${account.connector_name}, ${modeWords(account.environment)}` : undefined}
      back={back}
      large
      aside={aside}
    >
      {head.stale && head.error ? (
        <Notice tone="warning" title="The account could not be refreshed" action={{ label: "Try again", onPress: () => onRetry("head") }}>
          {head.error.message}
        </Notice>
      ) : null}
      {ui.failure ? (
        <Notice
          tone="danger"
          title={`${accountKey} was not ${ui.failure.action === "halt" ? "halted" : "resumed"}`}
          action={{ label: "Try again", onPress: () => onAsk(ui.failure?.action ?? "halt") }}
        >
          {`${ui.failure.error.message} The account is unchanged.`}
        </Notice>
      ) : null}
      {ui.connect?.phase === "failed" ? (
        <Notice tone="danger" title={`${accountKey} did not connect`} action={props.onConnect ? { label: "Try again", onPress: props.onConnect } : undefined}>
          {`${ui.connect.error.message} Nothing changed on the account.`}
        </Notice>
      ) : null}
      {ui.connected ? (
        <Notice tone="success" title={`${accountKey} is connected`}>
          Its balances, open orders and fills are read again now.
        </Notice>
      ) : null}
      <FillNotes notes={live.notes} orders={blocks.orders} />
      {account ? <AccountCard account={account} ui={ui} onAsk={onAsk} onNewOrder={onNewOrder} onRemove={props.onRemove} /> : <HeadSkeleton slow={head.slow} />}
      {account ? props.session : null}
      {props.run}
      {account && props.versions && (props.run || unavailable) ? (
        // The Run section says what runs and changes it: the Strategy block would say the same twice. An account that no
        // connector serves can change nothing: only what it ran is listed.
        <HistoryCard versions={props.versions} onRetry={onRetry} />
      ) : account && props.versions && props.onSwitch ? (
        <Columns
          ratio="1:2"
          main={<StrategyCard account={account} versions={props.versions} onRetry={onRetry} onSwitch={props.onSwitch} onOpenStrategy={props.onOpenStrategy} />}
          side={<HistoryCard versions={props.versions} onRetry={onRetry} />}
        />
      ) : null}
      {unavailable ? null : needsAuth && account ? (
        <Card title="Balances, orders and fills">
          <SignInOnPc account={account} onConnect={props.onConnect} onSignIn={props.onSignIn} />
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
                <ProfitAndLoss snapshot={snapshot} />
                <Heading level={3}>{`Positions (${snapshot.positions.length})`}</Heading>
                <Positions snapshot={snapshot} />
              </Stack>
            )}
          </Block>
          <Block
            title="Open orders"
            noun="the open orders"
            state={blocks.orders}
            shape="table"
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
            shape="table"
            rows={5}
            onRetry={() => onRetry("fills")}
            actions={(fills) => (fills.length === 0 ? null : <Text size="sm" tone="muted">{`Newest ${plural(fills.length, "fill")}`}</Text>)}
          >
            {(fills) => (
              <Stack gap={3}>
                <Fills fills={fills} fresh={live.fresh} />
                {fillNotes(fills).map((note) => (
                  <Text key={note} size="sm" tone="muted">{note}</Text>
                ))}
                {hasMoreFills(fills, ui.fillRows) ? (
                  <Stack direction="row" gap={2} wrap>
                    <Button variant="secondary" label={`Show ${ui.page} more`} onPress={onMoreFills} />
                  </Stack>
                ) : null}
              </Stack>
            )}
          </Block>
        </>
      )}
      {unavailable ? null : (
        <Grid min={420} gap={4}>
          <HealthBlock account={account} state={blocks.doctor} ui={ui.health} onRun={props.onRunHealth} onRetry={() => onRetry("doctor")} />
          {needsAuth ? null : (
            <Block title="Drift" noun="the drift" state={blocks.drift} shape="rows" rows={3} onRetry={() => onRetry("drift")}>
              {({ report }) => <Drift drift={report} />}
            </Block>
          )}
        </Grid>
      )}
      {ui.confirming === "resume" ? <ResumeDialog account={account} onCancel={onCancel} onConfirm={onConfirm} /> : null}
      {ui.connect?.phase === "code" && props.onWay && props.onCode && props.onResend && props.onVerify && props.onCloseConnect ? (
        <ConnectDialog
          accountKey={accountKey}
          entry={ui.connect.entry}
          onWay={props.onWay}
          onCode={props.onCode}
          onResend={props.onResend}
          onVerify={props.onVerify}
          onClose={props.onCloseConnect}
        />
      ) : null}
      {props.dialog}
    </Screen>
  );
}
