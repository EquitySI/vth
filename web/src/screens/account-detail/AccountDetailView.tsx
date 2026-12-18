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
  KeyValue,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Stat,
  Table,
  Text,
  useDevice,
  type DotTone,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatClock, formatDateTime, plural } from "../shared/format";
import { ModeBadge, StatusBadge, modeWords, STATUS_WORD } from "../connectors/badges";
import { limitLines } from "../connectors/format";
import { versionSentence } from "../switch-version/versions";
import { Block } from "./Block";
import { ConnectDialog } from "./ConnectDialog";
import { HealthBlock } from "./HealthBlock";
import { SignInOnPc } from "./SignInOnPc";
import { HistoryCard, StrategyCard } from "./StrategyBlocks";
import {
  DRIFT_WORDS,
  amount,
  bps,
  feeText,
  fillRate,
  filledOf,
  hasGap,
  marketValue,
  orderStatusWords,
  sentOf,
  sideWord,
} from "./format";
import { hasMoreFills, needsConnect, type AccountAction, type AccountBlocks, type AccountUi, type BlockName, type Live, type VersionBlocks } from "./screen";

// S-19: Account detail with halt (Spec 16 section 18.19). A pure view of six ScreenStates, one for the
// account and one for each block that loads on its own. Every platform can halt (D-111); resume is the
// PC's, and enabling trading and the limits are the PC's too and not part of this screen's calls.

export interface AccountDetailViewProps {
  accountKey: string;
  blocks: AccountBlocks;
  ui: AccountUi;
  live: Live;
  /** The way back to the list, when the list is not beside the account. */
  onBack?: (() => void) | undefined;
  onRetry: (block: BlockName | "head") => void;
  onMoreFills: () => void;
  onAsk: (action: AccountAction) => void;
  onCancel: () => void;
  onConfirm: () => void;
  /** Opens the order ticket (S-20) beside the account. PC only: left out, no button is drawn. */
  onNewOrder?: (() => void) | undefined;
  /** Opens the sign-in dialog, the venue's own steps typed there; PC only: left out, the page says where to sign in. */
  onSignIn?: (() => void) | undefined;
  /** Connect (PC only: left out, no button is drawn): logs in with the stored credentials; the code it asks for; the
   * health check. */
  onConnect?: (() => void) | undefined;
  onWay?: ((way: string) => void) | undefined;
  onCode?: ((value: string) => void) | undefined;
  onResend?: (() => void) | undefined;
  onVerify?: (() => void) | undefined;
  onCloseConnect?: (() => void) | undefined;
  onRunHealth?: (() => void) | undefined;
  /** The version's history, members and choices: the PC's Strategy blocks are drawn with them and `onSwitch`. */
  versions?: VersionBlocks | undefined;
  /** Opens the switch dialog for a target: "NAME@V", "rollback" or "none". PC only. */
  onSwitch?: ((target: AssignTarget) => void) | undefined;
  onOpenStrategy?: ((name: string, version: number) => void) | undefined;
  /** The address asks for a switch and this device has none: it says where to do it. */
  switchElsewhere?: boolean | undefined;
  /** The Halt sheet over the account (`components/halt`), drawn while a halt is asked. */
  dialog?: ReactNode | undefined;
  /** The Run section (what the account runs, `live slot`). PC only: given, it takes the Strategy block's place. */
  run?: ReactNode | undefined;
}

/** The account's state as the app's dot, under the large title. */
const DOT: Record<AccountHead["status"], DotTone> = { live: "success", ready: "info", halted: "danger", needs_auth: "warning" };

const ACTION_WORD: Record<AccountAction, string> = { halt: "Halt", resume: "Resume" };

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
        { key: "updated", header: "Updated", optional: true, cell: (order) => <Text size="sm" tone="muted">{formatClock(order.updated_at)}</Text> },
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
        { key: "price", header: "Price", align: "end", cell: (fill) => <Text variant="number">{amount(fill.price)}</Text> },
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
  const { platform } = useDevice();
  const pc = platform === "pc";
  const halting = ui.sending === "halt";
  const resuming = ui.sending === "resume";
  const version = activeVersion(account);
  if (account.status === "halted") {
    return (
      <Stack gap={3}>
        <Text weight="medium">New orders on this account are refused until someone resumes it on the PC.</Text>
        {version ? <Text size="sm">{`Its version ${version} is stopped with it.`}</Text> : null}
        <Text tone="muted" size="sm">Orders that were already open stay on the book. Cancelling them at the PC still works.</Text>
        {pc ? (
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
        ) : (
          <Text tone="muted" size="sm">{`To resume it, open Accounts at the PC, choose ${account.key} and press Resume.`}</Text>
        )}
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
      {account.session.present ? null : (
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
          fill={!pc}
          onPress={() => onAsk("halt")}
        />
        {pc && onNewOrder && account.session.present ? <Button variant="secondary" icon="plus" label="New order" context={account.key} popup="dialog" onPress={onNewOrder} /> : null}
      </Stack>
      {pc ? null : <Text tone="muted" size="sm">Resuming, enabling trading and changing the limits are done at the PC.</Text>}
    </Stack>
  );
}

function AccountCard({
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
  const now = useNow();
  const { platform } = useDevice();
  return (
    <Card title="Account" tone={account.status === "halted" ? "danger" : "default"}>
      <Stack gap={4}>
        <Stack direction="row" gap={2} align="center" wrap>
          <ModeBadge environment={account.environment} />
          {platform === "pc" ? <StatusBadge status={account.status} announce /> : null}
        </Stack>
        <KeyValue
          items={[
            { label: "Connector", value: account.connector_name },
            { label: "Mode", value: modeWords(account.environment) },
            { label: "Limits", value: limitLines(account).join(", ") },
            { label: "Signed in", value: account.session.present ? formatAgo(account.authenticated_at, now) : "Never" },
            { label: "Status changed", value: formatAgo(account.updated_at, now) },
            // The PC has the Strategy card; the tablet and the phone show the version line only.
            ...(platform === "pc" ? [] : [{ label: "Strategy", value: versionSentence(account.strategy) }]),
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

function ConfirmDialog({
  action,
  account,
  openOrders,
  onCancel,
  onConfirm,
}: {
  action: AccountAction;
  account: AccountHead | null;
  openOrders: number | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const key = account?.key ?? "";
  const halt = action === "halt";
  return (
    <Dialog
      title={`${ACTION_WORD[action]} ${key}?`}
      icon={halt ? "halt" : "play"}
      tone={halt ? "danger" : "default"}
      onClose={onCancel}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={onCancel} />
          <Button variant={halt ? "danger" : "primary"} icon={halt ? "halt" : "play"} label={halt ? "Halt account" : "Resume account"} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={3}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Text variant="mono" weight="medium">{key}</Text>
          {account ? <ModeBadge environment={account.environment} /> : null}
        </Stack>
        <Text>
          {halt
            ? "New orders stop until someone resumes it on the PC."
            : "It can send new orders again, within its limits."}
        </Text>
        {halt && account && activeVersion(account) ? <Text>{`The version it runs, ${activeVersion(account)}, stops too.`}</Text> : null}
        <Text tone="muted" size="sm">
          {halt
            ? `${openOrders ? `${plural(openOrders, "open order")} stay on the book. ` : "Orders already open stay on the book. "}Cancelling them at the PC still works.${account?.environment === "LIVE" ? " This is a live account: real money." : " This is a sandbox account: test money."}`
            : `${account?.environment === "LIVE" ? "This is a live account: real money. " : "This is a sandbox account: test money. "}Limits: ${account ? limitLines(account).join(", ") : ""}.`}
        </Text>
      </Stack>
    </Dialog>
  );
}

export function AccountDetailView(props: AccountDetailViewProps) {
  const { accountKey, blocks, ui, live, onBack, onRetry, onMoreFills, onAsk, onCancel, onConfirm, onNewOrder } = props;
  const { head } = blocks;
  const { platform } = useDevice();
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
  const needsAuth = account !== null && !account.session.present;
  const pc = platform === "pc";
  const connecting = ui.connect?.phase === "connecting";
  const connect = pc && account !== null && props.onConnect !== undefined && needsConnect(account, now);
  const aside =
    pc && (head.fetched_at || connect) ? (
      <>
        {head.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(head.fetched_at)} UTC`}</Text> : null}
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
      status={account && !pc ? { tone: DOT[account.status], label: STATUS_WORD[account.status], announce: true } : undefined}
      aside={aside}
    >
      {!pc && head.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(head.fetched_at)} UTC`}</Text> : null}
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
      {live.notes.map((note) => (
        <Notice key={note.fill.fill_id} tone="info" title={`${sideWord(note.fill.side)} order on ${note.fill.symbol} filled at ${amount(note.fill.price)}`}>
          {`${amount(note.fill.qty)} ${note.fill.symbol} filled. The order left the open orders, and the balances and the drift were updated.`}
        </Notice>
      ))}
      {props.switchElsewhere ? (
        <Notice tone="info" icon="monitor" title="Switch versions on the PC">
          {`Open ${accountKey} in the PC app to switch, roll back or unassign its version. Halt works from here.`}
        </Notice>
      ) : null}
      {account ? <AccountCard account={account} ui={ui} onAsk={onAsk} onNewOrder={onNewOrder} /> : <HeadSkeleton slow={head.slow} />}
      {pc ? props.run : null}
      {pc && account && props.versions && props.run ? (
        // The Run section says what runs and changes it: the Strategy block would say the same twice.
        <HistoryCard versions={props.versions} onRetry={onRetry} />
      ) : pc && account && props.versions && props.onSwitch ? (
        <Columns
          ratio="1:2"
          main={<StrategyCard account={account} versions={props.versions} onRetry={onRetry} onSwitch={props.onSwitch} onOpenStrategy={props.onOpenStrategy} />}
          side={<HistoryCard versions={props.versions} onRetry={onRetry} />}
        />
      ) : null}
      {needsAuth && account ? (
        <Card title="Balances, orders and fills">
          <SignInOnPc account={account} onConnect={pc ? props.onConnect : undefined} onSignIn={props.onSignIn} />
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
      <Grid min={420} gap={4}>
        <HealthBlock account={account} state={blocks.doctor} ui={ui.health} onRun={pc ? props.onRunHealth : undefined} onRetry={() => onRetry("doctor")} />
        {needsAuth ? null : (
          <Block title="Drift" noun="the drift" state={blocks.drift} shape="rows" rows={3} onRetry={() => onRetry("drift")}>
            {(drift) => <Drift drift={drift} />}
          </Block>
        )}
      </Grid>
      {ui.confirming === "resume" ? (
        <ConfirmDialog
          action={ui.confirming}
          account={account}
          openOrders={blocks.orders.data ? blocks.orders.data.length : null}
          onCancel={onCancel}
          onConfirm={onConfirm}
        />
      ) : null}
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
