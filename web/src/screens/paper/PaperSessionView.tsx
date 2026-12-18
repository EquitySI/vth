import type { ScreenState } from "../../design/contract/common";
import type { PaperControl, PaperPosition, PaperTable, PaperView } from "../../design/contract/paper";
import {
  Badge,
  BlockTable,
  Button,
  Card,
  Columns,
  Dialog,
  Divider,
  EmptyState,
  KeyValue,
  LineChart,
  MetricStrip,
  Notice,
  Screen,
  Segmented,
  Skeleton,
  Stack,
  StatBar,
  Table,
  Text,
  Toolbar,
  useDevice,
  type BadgeProps,
  type DotTone,
} from "../../design/primitives";
import { fiveMetrics } from "../runs/metrics";
import { formatClock, formatCount, formatDateTime, formatDay, formatPercent, plural } from "../shared/format";
import {
  describeEvent,
  equityPoints,
  eventKey,
  formatAmount,
  formatPrice,
  formatQty,
  formatSigned,
  investedValue,
  markPrice,
  numeric,
  phaseOf,
  startedText,
  tableRows,
  text,
  unrealized,
  type Fresh,
  type Phase,
  type Row,
} from "./format";
import { EVENTS_PAGE, type PaperTab, type PaperUi } from "./screen";

// S-17: Paper (Spec 16 section 18.17). A pure view of a ScreenState<PaperView>; the container holds the
// state, polls the status and sends the controls.

export interface PaperSessionViewProps {
  state: ScreenState<PaperView>;
  ui: PaperUi;
  /** Rows and events that arrived with the last poll: marked New. */
  fresh: Fresh;
  onRetry: () => void;
  onTab: (tab: PaperTab) => void;
  onMoreRows: () => void;
  onMoreEvents: () => void;
  /** A control button was pressed: the sheet that names the session opens. */
  onAsk: (control: PaperControl) => void;
  onCancel: () => void;
  onConfirm: () => void;
  /** Go to an address of this app. */
  onOpen: (address: string) => void;
  /** Where the equity chart's readout starts, as a share of its width: the gallery shows one. */
  point?: number | undefined;
}

const PHASE: Record<Phase, { label: string; tone: NonNullable<BadgeProps["tone"]>; icon?: BadgeProps["icon"]; dot?: boolean }> = {
  running: { label: "Running", tone: "success", dot: true },
  paused: { label: "Paused", tone: "warning", icon: "pause" },
  stopped: { label: "Stopped", tone: "muted", icon: "stop" },
  pausing: { label: "Pausing", tone: "info", icon: "clock" },
  resuming: { label: "Resuming", tone: "info", icon: "clock" },
  stopping: { label: "Stopping", tone: "warning", icon: "clock" },
};

/** The phase as the app's dot, under the large title. */
const DOT: Record<Phase, DotTone> = { running: "success", paused: "warning", stopped: "muted", pausing: "info", resuming: "info", stopping: "warning" };

const CONTROL_LABEL: Record<PaperControl, string> = {
  pause: "Pause",
  resume: "Resume",
  stop: "Stop",
  stop_flatten: "Stop and flatten",
};

const CONTROL_COMMAND: Record<PaperControl, string> = {
  pause: "vth paper pause",
  resume: "vth paper resume",
  stop: "vth paper stop",
  stop_flatten: "vth paper stop --flatten",
};

function Loading({ slow }: { slow: boolean }) {
  return (
    <Stack gap={4}>
      <Skeleton label="Loading the paper session" slow={slow} shape="figures" />
      <Skeleton label="Loading the equity chart" shape="chart" />
      <Skeleton label="Loading the positions" shape="table" rows={3} />
      <Skeleton label="Loading the fills" shape="table" rows={6} />
    </Stack>
  );
}

function NoSession({ onOpen }: { onOpen: (address: string) => void }) {
  const { platform } = useDevice();
  return platform === "pc" ? (
    <EmptyState
      icon="paper"
      title="No paper session"
      action={{ label: "Open Alpha Studio", onPress: () => onOpen("/research/alphas"), variant: "primary" }}
    >
      <Text tone="muted">Start one from Alpha Studio or with vth paper start. Its equity, positions and fills appear here.</Text>
    </EmptyState>
  ) : (
    <EmptyState icon="monitor" title="No paper session on the PC">
      <Text tone="muted">Start one at the PC with vth paper start. Watching and stopping it works from here.</Text>
    </EmptyState>
  );
}

function ConfirmDialog({
  control,
  view,
  onCancel,
  onConfirm,
}: {
  control: PaperControl;
  view: PaperView;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const session = view.status.session;
  const name = `paper session ${session?.id ?? ""} (${session?.alpha ?? ""})`;
  const open = view.status.positions.length;
  const copy = {
    pause: {
      title: `Pause ${name}?`,
      body: "It places no orders from its next bar. Its positions stay open and are marked on each bar. You can resume it at any time.",
      action: "Pause",
      icon: "pause",
      tone: "default",
    },
    resume: {
      title: `Resume ${name}?`,
      body: "It starts placing orders again from its next bar.",
      action: "Resume",
      icon: "play",
      tone: "default",
    },
    stop: {
      title: `Stop ${name}?`,
      body: `The loop on the PC stops on its next bar. ${open > 0 ? `Its ${plural(open, "open position")} stay open and are not sold.` : "It holds no positions."} A stopped session cannot be started again.`,
      action: "Stop session",
      icon: "stop",
      tone: "danger",
    },
    stop_flatten: {
      title: `Stop and flatten ${name}?`,
      body: `${open > 0 ? `It sells all ${plural(open, "open position")} at market on its next bar, then stops.` : "It holds no positions, so nothing is sold. It stops on its next bar."} This cannot be undone, and a stopped session cannot be started again.`,
      action: "Stop and flatten",
      icon: "halt",
      tone: "danger",
    },
  } as const;
  const item = copy[control];
  return (
    <Dialog
      title={item.title}
      icon={item.icon}
      tone={item.tone}
      onClose={onCancel}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={onCancel} />
          <Button variant={item.tone === "danger" ? "danger" : "primary"} label={item.action} onPress={onConfirm} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{item.body}</Text>
        {view.status.equity !== null ? (
          <Text tone="muted" size="sm">{`Equity now ${formatAmount(view.status.equity)}.`}</Text>
        ) : null}
      </Stack>
    </Dialog>
  );
}

function Controls({
  phase,
  pending,
  onAsk,
}: {
  phase: Phase;
  pending: PaperControl | null;
  onAsk: (control: PaperControl) => void;
}) {
  if (phase === "stopped") {
    return null;
  }
  const waiting = pending !== null;
  const paused = phase === "paused" || phase === "resuming";
  return (
    <>
      {paused ? (
        <Button
          icon="play"
          variant="primary"
          label={pending === "resume" ? "Resuming..." : "Resume"}
          busy={pending === "resume"}
          disabled={waiting}
          onPress={() => onAsk("resume")}
        />
      ) : (
        <Button
          icon="pause"
          variant="secondary"
          label={pending === "pause" ? "Pausing..." : "Pause"}
          busy={pending === "pause"}
          disabled={waiting}
          onPress={() => onAsk("pause")}
        />
      )}
      <Button
        icon="stop"
        variant="secondary"
        label={pending === "stop" ? "Stopping..." : "Stop"}
        busy={pending === "stop"}
        disabled={waiting}
        onPress={() => onAsk("stop")}
      />
      <Button
        icon="halt"
        variant="danger"
        label={pending === "stop_flatten" ? "Stopping..." : "Stop and flatten"}
        busy={pending === "stop_flatten"}
        disabled={waiting}
        onPress={() => onAsk("stop_flatten")}
      />
    </>
  );
}

function sideTone(value: number | null): "danger" | "success" | "muted" {
  return value === null || value === 0 ? "muted" : value < 0 ? "danger" : "success";
}

function PositionsTable({ positions, flat }: { positions: PaperPosition[]; flat: string }) {
  if (positions.length === 0) {
    return <Text tone="muted">{flat}</Text>;
  }
  return (
    <Table
      label="Positions"
      dense
      rows={positions}
      rowKey={(position) => position.symbol}
      columns={[
        { key: "symbol", header: "Symbol", primary: true, cell: (p) => <Text weight="medium">{p.symbol}</Text> },
        { key: "qty", header: "Quantity", align: "end", cell: (p) => <Text variant="number">{formatQty(p.qty)}</Text> },
        { key: "avg", header: "Average price", align: "end", optional: true, cell: (p) => <Text variant="number">{formatPrice(p.avg_price)}</Text> },
        { key: "mark", header: "Mark price", align: "end", optional: true, cell: (p) => <Text variant="number">{formatPrice(markPrice(p))}</Text> },
        { key: "value", header: "Value", align: "end", cell: (p) => <Text variant="number">{formatAmount(p.market_value)}</Text> },
        {
          key: "pnl",
          header: "Unrealized P&L",
          align: "end",
          cell: (p) => (
            <Text variant="number" tone={sideTone(unrealized(p))}>
              {formatAmount(unrealized(p), { sign: true })}
            </Text>
          ),
        },
      ]}
    />
  );
}

function SideText({ side }: { side: string }) {
  return <Text weight="medium" tone={side === "BUY" ? "success" : side === "SELL" ? "danger" : "default"}>{side}</Text>;
}

function FillsTable({ rows, fresh }: { rows: Row[]; fresh: readonly string[] }) {
  return (
    <Table
      label="Fills, newest first"
      dense
      rows={rows}
      rowKey={(row) => text(row, "fill_id")}
      highlight={(row) => fresh.includes(text(row, "fill_id"))}
      columns={[
        {
          key: "order",
          header: "Order",
          primary: true,
          cell: (row) => (
            <Stack direction="row" gap={2} align="center" wrap>
              <SideText side={text(row, "side")} />
              <Text weight="medium">{text(row, "symbol")}</Text>
              {fresh.includes(text(row, "fill_id")) ? <Badge label="New" tone="info" /> : null}
            </Stack>
          ),
        },
        { key: "time", header: "Time", cell: (row) => <Text variant="number" size="sm">{formatDateTime(text(row, "datetime"))}</Text> },
        { key: "qty", header: "Quantity", align: "end", cell: (row) => <Text variant="number">{formatQty(numeric(row, "qty"))}</Text> },
        { key: "price", header: "Price", align: "end", cell: (row) => <Text variant="number">{formatPrice(numeric(row, "price"))}</Text> },
        { key: "fee", header: "Fee", align: "end", optional: true, cell: (row) => <Text variant="number">{formatAmount(numeric(row, "fee"))}</Text> },
        {
          key: "pnl",
          header: "P&L",
          align: "end",
          cell: (row) => (
            <Text variant="number" tone={sideTone(numeric(row, "pnl"))}>
              {formatAmount(numeric(row, "pnl"), { sign: true })}
            </Text>
          ),
        },
        { key: "reason", header: "Reason", optional: true, cell: (row) => <Text variant="mono" size="sm" tone="muted">{text(row, "reason")}</Text> },
      ]}
    />
  );
}

function DecisionsTable({ rows }: { rows: Row[] }) {
  return (
    <Table
      label="Decisions, newest first"
      dense
      rows={rows}
      rowKey={(row) => `${text(row, "datetime")}|${text(row, "symbol")}`}
      columns={[
        { key: "symbol", header: "Symbol", primary: true, cell: (row) => <Text weight="medium">{text(row, "symbol")}</Text> },
        { key: "time", header: "Time", cell: (row) => <Text variant="number" size="sm">{formatDateTime(text(row, "datetime"))}</Text> },
        { key: "raw", header: "Raw weight", align: "end", cell: (row) => <Text variant="number">{formatQty(numeric(row, "raw_weight"))}</Text> },
        { key: "target", header: "Target weight", align: "end", cell: (row) => <Text variant="number">{formatQty(numeric(row, "target_weight"))}</Text> },
        { key: "rule", header: "Rule", cell: (row) => <Text variant="mono" size="sm" tone="muted">{text(row, "rule")}</Text> },
      ]}
    />
  );
}

function TableBlock({
  view,
  ui,
  fresh,
  onTab,
  onMoreRows,
}: Pick<PaperSessionViewProps, "ui" | "fresh" | "onTab" | "onMoreRows"> & { view: PaperView }) {
  const table: PaperTable | null = view.table;
  const total = ui.tab === "fills" ? view.status.counts.fills : view.status.counts.decisions;
  const rows = tableRows(table);
  const loaded = table?.name === ui.tab;
  const noun = ui.tab === "fills" ? "fills" : "decisions";
  return (
    <Card
      title={ui.tab === "fills" ? "Fills" : "Decisions"}
      actions={
        <Segmented
          label="Table"
          size="sm"
          value={ui.tab}
          onChange={(value) => onTab(value === "decisions" ? "decisions" : "fills")}
          options={[
            { value: "fills", label: "Fills" },
            { value: "decisions", label: "Decisions" },
          ]}
        />
      }
    >
      {!loaded ? (
        <Skeleton label={`Loading the ${noun}`} shape="table" rows={5} />
      ) : rows.length === 0 ? (
        <Text tone="muted">{`No ${noun} yet. They appear here as the session trades.`}</Text>
      ) : (
        <>
          <Text size="sm" tone="muted" announce>{`Showing ${formatCount(rows.length)} of ${formatCount(total)} ${noun}, newest first.`}</Text>
          {ui.tab === "fills" ? <FillsTable rows={rows} fresh={fresh.fills} /> : <DecisionsTable rows={rows} />}
          {rows.length < total ? (
            <Stack direction="row" justify="center">
              <Button variant="secondary" label={`Show ${Math.min(ui.page, total - rows.length)} more`} onPress={onMoreRows} />
            </Stack>
          ) : null}
        </>
      )}
    </Card>
  );
}

function EventsBlock({ view, ui, fresh, onMoreEvents }: Pick<PaperSessionViewProps, "ui" | "fresh" | "onMoreEvents"> & { view: PaperView }) {
  const events = [...view.status.events].reverse();
  const shown = events.slice(0, ui.events);
  return (
    <Card title="Events">
      {events.length === 0 ? (
        <Text tone="muted">No events yet.</Text>
      ) : (
        <>
          <Stack gap={2}>
            {shown.map((event, index) => (
              <Stack key={eventKey(event)} gap={2}>
                {index > 0 ? <Divider /> : null}
                <Stack direction="row" gap={2} align="center" wrap>
                  <Text variant="mono" size="sm" weight="medium">{event.code}</Text>
                  {fresh.events.includes(eventKey(event)) ? <Badge label="New" tone="info" /> : null}
                </Stack>
                <Text size="sm" tone="muted">{`${formatDateTime(event.at)} UTC. ${describeEvent(event)}`}</Text>
              </Stack>
            ))}
          </Stack>
          {shown.length < events.length ? (
            <Stack direction="row" justify="center">
              <Button variant="secondary" label={`Show ${Math.min(EVENTS_PAGE, events.length - shown.length)} more`} onPress={onMoreEvents} />
            </Stack>
          ) : null}
        </>
      )}
    </Card>
  );
}

function toneOf(value: number | null): "danger" | "success" | undefined {
  return value === null || value === 0 ? undefined : value < 0 ? "danger" : "success";
}

/** The members of a version's session (Spec 40 section 6): their weights and contributions, and the one line the
 * contributions leave to the total return. */
function MembersCard({ status, onOpen }: { status: PaperView["status"]; onOpen: (address: string) => void }) {
  const strategy = status.session?.strategy;
  if (!strategy) {
    return null;
  }
  const name = `${strategy.name}@${strategy.version}`;
  const percent = (value: number | null) => formatPercent(value, { sign: true });
  const total = status.metrics?.total_return ?? null;
  const sum = (value: number | null) => ({ values: ["", percent(value)], tones: [undefined, toneOf(value)] });
  return (
    <Card
      title="Members"
      actions={<Button variant="link" label={`Open ${name}`} onPress={() => onOpen(`/research/strategies/${strategy.name}?version=${strategy.version}`)} />}
    >
      <Stack gap={2}>
        <BlockTable
          label={`Members of ${name} in this session`}
          columns={[{ title: "Weight" }, { title: "Contribution" }]}
          rows={[
            ...status.members.map((member) => ({
              label: member.alpha,
              values: [formatPercent(member.weight, { decimals: 0 }), percent(member.contribution)],
              tones: [undefined, toneOf(member.contribution)],
            })),
            { label: "Netting, costs and limits", ...sum(status.residual) },
            { label: "Total return", ...sum(total) },
          ]}
        />
        <Text size="sm" tone="muted">Over the session so far. Contributions are before costs; with the netting line they add up to the total return.</Text>
      </Stack>
    </Card>
  );
}

function chartLabel(points: { t: number; v: number }[]): string {
  const values = points.map((point) => point.v);
  const first = points[0];
  const last = points[points.length - 1];
  return `Equity over the last ${formatCount(points.length)} bars: from ${formatAmount(first?.v)} to ${formatAmount(last?.v)}, highest ${formatAmount(Math.max(...values))}, lowest ${formatAmount(Math.min(...values))}.`;
}

function axis(value: number): string {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value);
}

function barTime(t: number): string {
  const iso = new Date(t).toISOString();
  return `${formatDay(iso)} ${formatClock(iso).slice(0, 5)}`;
}

function SessionBody(props: PaperSessionViewProps & { view: PaperView }) {
  const { view, state, ui, fresh, onRetry, onAsk, onCancel, onConfirm } = props;
  const pc = useDevice().platform === "pc";
  const status = view.status;
  const session = status.session;
  if (!session) {
    return null;
  }
  const pending = view.pending_control ?? ui.sending;
  const phase = phaseOf(status.control_state, view.pending_control ?? ui.sending);
  const points = equityPoints(view.equity);
  const meta = PHASE[phase];
  const invested = investedValue(status.positions);
  const stopped = status.control_state === "stopped";
  const flat =
    stopped && status.flatten_on_stop
      ? "Flat. Every position was closed at market when the session stopped."
      : "No open positions. The session holds cash only.";
  const stoppedEvent = [...status.events].reverse().find((event) => event.code === "CONTROL_STOPPED");
  const result = (
    <MetricStrip
      label={`Result of session ${session.id}`}
      items={fiveMetrics(status.metrics ?? {})}
      extra={[
        { label: "Bars", value: formatCount(status.counts.bars) },
        { label: "Fills", value: formatCount(status.counts.fills) },
        { label: "Decisions", value: formatCount(status.counts.decisions) },
      ]}
    />
  );
  return (
    <Screen
      title="Paper"
      subtitle={`${session.strategy ? "Strategy " : ""}${session.alpha} on ${session.profile}, ${session.interval} bars`}
      large
      views
      status={{ tone: DOT[phase], label: meta.label, announce: true }}
      aside={
        pc && state.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(state.fetched_at)} UTC`}</Text> : undefined
      }
    >
      {state.stale && state.error ? (
        <Notice
          tone="warning"
          title="The status could not be refreshed"
          action={{ label: "Try again", onPress: onRetry }}
        >
          {`${state.error.message} Showing the status from ${state.fetched_at ? formatClock(state.fetched_at) : "earlier"} UTC.`}
        </Notice>
      ) : null}
      {ui.failure ? (
        <Notice tone="danger" title={`${CONTROL_LABEL[ui.failure.control]} did not go through`}>
          {`${ui.failure.error.message} The session is unchanged. Try again, or run ${CONTROL_COMMAND[ui.failure.control]} on the PC.`}
        </Notice>
      ) : null}
      {pending && pending !== "pause" && pending !== "resume" ? (
        <Notice tone="info" icon="clock" title="Stop sent. Waiting for the session to stop">
          {pending === "stop_flatten"
            ? "The loop on the PC sells the positions at market on its next bar, then stops. All controls wait until the status changes."
            : "The loop on the PC stops on its next bar. All controls wait until the status changes."}
        </Notice>
      ) : null}
      {status.control_state === "paused" && !pending ? (
        <Notice tone="warning" icon="pause" title="Paused: no orders are placed">
          Positions stay open and are marked on each bar. Resume to place orders again.
        </Notice>
      ) : null}
      {stopped ? (
        <Notice tone="info" icon="stop" title="This session has stopped">
          {`${status.flatten_on_stop ? "Its positions were closed at market." : "Its positions were left open."}${stoppedEvent ? ` Stopped at ${formatDateTime(stoppedEvent.at)} UTC.` : ""} Start a new one from Alpha Studio on the PC or with vth paper start.`}
        </Notice>
      ) : null}
      <Toolbar
        label="Session"
        start={
          <>
            {pc ? <Badge label={meta.label} tone={meta.tone} dot={meta.dot ?? false} icon={meta.icon} announce /> : null}
            {!pc && state.fetched_at ? <Text size="sm" tone="muted">{`Updated ${formatClock(state.fetched_at)} UTC`}</Text> : null}
            <Text size="sm" tone="muted">{`Last bar ${formatDateTime(status.last_bar)} UTC`}</Text>
          </>
        }
        end={<Controls phase={phase} pending={pending} onAsk={onAsk} />}
      />
      <StatBar
        tiles
        label="Account of the session"
        items={[
          { label: stopped ? "Final equity" : "Equity", value: formatAmount(status.equity) },
          { label: "Cash", value: formatAmount(status.cash) },
          { label: "Invested", value: formatAmount(invested), note: plural(status.positions.length, "position") },
          {
            label: stopped ? "Final drawdown" : "Drawdown now",
            value: formatSigned(status.drawdown),
            tone: (status.drawdown ?? 0) <= -0.1 ? "danger" : undefined,
            note: "below the peak",
          },
        ]}
      />
      {pc ? (
        result
      ) : (
        <Card>{result}</Card>
      )}
      <Columns
        main={
          <>
            <Card title="Equity">
              {points.length > 1 ? (
                <LineChart
                  name="Paper equity"
                  label={chartLabel(points)}
                  series={[{ id: "equity", label: "Equity", color: "accent", points, fill: true }]}
                  baseline={points[0]?.v}
                  yFormat={axis}
                  xFormat={barTime}
                  valueFormat={(value) => (status.currency ? `${formatAmount(value)}\u00a0${status.currency}` : formatAmount(value))}
                  defaultPoint={props.point}
                  height={200}
                />
              ) : (
                <Text tone="muted">The equity curve appears after the first bars.</Text>
              )}
            </Card>
            <Card title="Positions">
              <PositionsTable positions={status.positions} flat={flat} />
            </Card>
            <TableBlock view={view} ui={ui} fresh={fresh} onTab={props.onTab} onMoreRows={props.onMoreRows} />
          </>
        }
        side={
          <>
            {pc ? <MembersCard status={status} onOpen={props.onOpen} /> : null}
            <Card title="Session">
              <KeyValue
                columns={1}
                items={[
                  { label: "Session", value: session.id, mono: true },
                  { label: session.strategy ? "Strategy version and profile" : "Alpha and profile", value: `${session.alpha} on ${session.profile}` },
                  { label: "Feed", value: `${session.feed}, ${session.interval} bars`, mono: true },
                  { label: "Started", value: startedText(session.started_at) },
                  {
                    label: "Limits",
                    value: `${session.max_order_value === null ? "No limit" : `${formatAmount(session.max_order_value)} per order`}, ${session.max_orders_per_bar === null ? "no limit" : `${formatCount(session.max_orders_per_bar)} orders`} per bar`,
                  },
                ]}
              />
            </Card>
            <EventsBlock view={view} ui={ui} fresh={fresh} onMoreEvents={props.onMoreEvents} />
          </>
        }
      />
      {ui.confirming ? <ConfirmDialog control={ui.confirming} view={view} onCancel={onCancel} onConfirm={onConfirm} /> : null}
    </Screen>
  );
}

export function PaperSessionView(props: PaperSessionViewProps) {
  const { state, onRetry, onOpen } = props;
  if (state.status === "loading") {
    return (
      <Screen title="Paper" large views>
        <Loading slow={state.slow} />
      </Screen>
    );
  }
  if (state.status === "error" || !state.data) {
    return (
      <Screen title="Paper" large views>
        <Notice tone="danger" title="The paper status did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The paper status did not answer."}
        </Notice>
      </Screen>
    );
  }
  if (state.status === "empty" || state.data.status.session === null) {
    return (
      <Screen title="Paper" large views>
        <NoSession onOpen={onOpen} />
      </Screen>
    );
  }
  return <SessionBody {...props} view={state.data} />;
}
