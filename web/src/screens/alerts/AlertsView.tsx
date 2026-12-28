import type { ReactNode } from "react";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import {
  Button,
  EmptyState,
  ListToolbar,
  Notice,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Text,
  useColumnChoice,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { ALERT_COLUMNS, AlertsList } from "./AlertsList";
import { detailOf, shownLine, PAGE_SIZE, type AlertFilter, type AlertsModel } from "./alertsModel";
import { countLine } from "./format";

// S-37: the alerts list (Spec 30 section 14.9 and 14.10, Spec 16 section 18.34). A pure view of its state, in the
// list pattern: the toolbar with the Show filter, the count and the columns, then the dense table. The detail of the
// selected alert is in the other pane.

export interface AlertsViewProps {
  state: ScreenState<AlertsModel>;
  filter: AlertFilter;
  /** A read the PC refused (a tap, a selection or Open): the alert and the server's message. */
  failed?: { id: string; message: string } | null | undefined;
  markingAll?: boolean | undefined;
  /** Mark all read was refused: the server's message. */
  markAllFailed?: string | null | undefined;
  /** How many alerts the last Mark all read cleared. */
  cleared?: number | null | undefined;
  /** The alert that a tap found gone (ALERT_NOT_FOUND): a newer alert of its kind replaced it. */
  replaced?: string | null | undefined;
  loadingMore?: boolean | undefined;
  moreFailed?: boolean | undefined;
  /** The connection is down: the last list is shown quiet, under the connection banner. */
  dimmed?: boolean | undefined;
  onFilter: (filter: AlertFilter) => void;
  onMarkAll: () => void;
  /** Open (the row's menu, the detail): reads the alert and opens its link. */
  onOpen: (id: string) => void;
  /** A press on the subject: shows the detail and reads the alert. */
  onSelect: (id: string) => void;
  onMore: () => void;
  onRetry: () => void;
  onRetryRead?: ((id: string) => void) | undefined;
}

const EMPTY_WORDS = "The PC lists here when a live account halts, paper trading stops or pauses, an account needs a sign-in, a run ends, or the examples are ready.";

export function AlertsView(props: AlertsViewProps) {
  const { state } = props;
  const model = state.data;

  if (state.status === "loading") {
    return (
      <Screen title="Alerts" large subtitle="Loading the alerts">
        <Skeleton label="Loading the alerts" shape="table" rows={8} slow={state.slow} />
      </Screen>
    );
  }
  if (!model || state.status === "error") {
    return (
      <Screen title="Alerts" large>
        <Failure error={state.error} onRetry={props.onRetry} />
      </Screen>
    );
  }
  if (state.status === "empty") {
    return (
      <Screen title="Alerts" large subtitle={countLine(model.unread, model.total, model.filter)}>
        <Filters {...props} total={model.total} />
        <Nothing filter={model.filter} />
      </Screen>
    );
  }
  return <List {...props} model={model} />;
}

/** The PC answered FORBIDDEN_COMMAND: it runs a vth without alerts. Anything else is an error with its words. */
function Failure({ error, onRetry }: { error: ErrorView | null; onRetry: () => void }) {
  if (error?.code === "FORBIDDEN_COMMAND") {
    return <EmptyState icon="bell" title="Update the PC to see alerts here." />;
  }
  const sentence = (text: string) => (/[.!?:]$/.test(text) ? text : `${text}.`);
  const lines = error ? [sentence(error.message), ...error.problems.map((problem) => sentence(`${problem.field}: ${problem.message}`))] : ["The server did not answer."];
  return (
    <Notice tone="danger" title="The alerts did not load" action={{ label: "Retry", onPress: onRetry }}>
      <Stack gap={1}>
        {lines.map((line) => (
          <Text key={line}>{line}</Text>
        ))}
      </Stack>
    </Notice>
  );
}

function Nothing({ filter }: { filter: AlertFilter }) {
  return filter === "unread" ? (
    <EmptyState icon="check" title="No unread alerts." />
  ) : (
    <EmptyState icon="bell" title="No alerts.">
      <Text tone="muted">{EMPTY_WORDS}</Text>
    </EmptyState>
  );
}

/** The toolbar: Show (Unread) in the Filter menu, the count in words, and the columns. */
function Filters({ filter, onFilter, total }: Pick<AlertsViewProps, "filter" | "onFilter"> & { total?: number | undefined }) {
  const choice = useColumnChoice("alerts");
  return (
    <ListToolbar
      label="Filter the alerts"
      filters={{
        fields: [{ id: "show", label: "Show", options: [{ value: "unread", label: "Unread" }], values: filter === "unread" ? ["unread"] : [] }],
        onChange: (_field, values) => onFilter(values[0] === "unread" ? "unread" : "all"),
        onClear: () => onFilter("all"),
      }}
      count={total === undefined ? undefined : plural(total, "alert")}
      columns={{
        items: ALERT_COLUMNS,
        visible: choice.wanted ?? ALERT_COLUMNS.map((column) => column.id),
        noRoom: choice.noRoom,
        onToggle: (id) => choice.toggle(id, ALERT_COLUMNS.map((column) => column.id)),
        onReset: choice.reset,
      }}
    />
  );
}

function List(props: AlertsViewProps & { model: AlertsModel }) {
  const { state, model } = props;
  const now = useNow();
  const refreshing = state.stale && !state.error;
  const aside: ReactNode = (
    <>
      {refreshing ? <Spinner label="Updating the alerts" /> : null}
      {model.unread > 0 ? (
        <Button
          label={props.markingAll ? "Marking..." : "Mark all read"}
          icon="check"
          variant="secondary"
          busy={props.markingAll === true}
          disabled={props.markingAll === true || props.dimmed === true}
          onPress={props.onMarkAll}
        />
      ) : null}
    </>
  );
  const added = model.fresh.length;
  return (
    <Screen title="Alerts" large subtitle={countLine(model.unread, model.total, model.filter)} aside={aside}>
      {state.stale && state.error && props.dimmed !== true ? (
        <Notice tone="warning" title="The alerts could not be refreshed" action={{ label: "Retry", onPress: props.onRetry }}>
          {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      {props.markAllFailed ? (
        <Notice tone="warning" title={`Could not mark the alerts read: ${props.markAllFailed}`} action={{ label: "Try again", onPress: props.onMarkAll }} />
      ) : null}
      {props.failed ? (
        <Notice
          tone="warning"
          title={`Could not mark ${props.failed.id} read: ${props.failed.message}`}
          {...(props.onRetryRead ? { action: { label: "Try again", onPress: () => props.onRetryRead?.(props.failed?.id ?? "") } } : {})}
        />
      ) : null}
      {props.replaced ? (
        <Notice tone="info" title={`${props.replaced} was replaced by a newer alert`}>
          A newer alert of the same kind took its place, so the list was loaded again.
        </Notice>
      ) : null}
      {added > 0 ? (
        <Notice tone="info" icon="bell" title={`${plural(added, "new alert")} since you opened this list`}>
          The new alert is at the top, marked New.
        </Notice>
      ) : null}
      <Filters filter={props.filter} onFilter={props.onFilter} total={model.total} />
      {props.cleared !== null && props.cleared !== undefined ? (
        <Text size="sm" tone="muted" announce>{`${plural(props.cleared, "alert")} marked read.`}</Text>
      ) : null}
      <AlertsList
        alerts={model.items}
        fresh={model.fresh}
        selected={detailOf(model)?.id ?? null}
        dimmed={props.dimmed === true}
        onOpen={props.onOpen}
        onSelect={props.onSelect}
      />
      <Pager {...props} model={model} />
    </Screen>
  );
}

function Pager({ model, loadingMore, moreFailed, onMore }: AlertsViewProps & { model: AlertsModel }) {
  const remaining = model.total - model.items.length;
  // The table's own footer counts the rows: the line says something only while more are left to show.
  if (model.next === null && !moreFailed) {
    return null;
  }
  return (
    <Stack gap={2} align="center">
      <Text size="sm" tone="muted">{shownLine(model)}</Text>
      {moreFailed ? <Text size="sm" tone="danger">The next alerts did not load. Press the button to try again.</Text> : null}
      {model.next !== null ? (
        <Button
          label={`Show ${formatCount(Math.min(PAGE_SIZE, Math.max(1, remaining)))} more`}
          variant="secondary"
          busy={loadingMore === true}
          onPress={onMore}
        />
      ) : null}
    </Stack>
  );
}
