import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { RunsFilters, RunsSort, RunsView as RunsContent } from "../../design/contract/runs";
import {
  Button,
  Dialog,
  EmptyState,
  ListDetail,
  Notice,
  PaneProvider,
  Screen,
  Spinner,
  Stack,
  Text,
  periodSentence,
  useDevice,
  type Device,
} from "../../design/primitives";
import type { PeriodFilter } from "../research-home/periodLists";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, plural } from "../shared/format";
import { AppRuns } from "./AppRuns";
import type { RunsMark } from "./format";
import { hasFilters } from "./runsModel";
import { RunsTable, RunsToolbar, useRunColumns } from "./RunsTable";

// S-08: the list of runs (Spec 16 section 18.8). A pure view of its state: the PC draws the list pattern (RunsTable: the
// search, Filter, Columns, a row menu and the sort headers `runs list --sort` takes); the phone and tablet draw their
// list in AppRuns, and a tablet shows the run it opened beside the list.

export interface RunsViewProps {
  state: ScreenState<RunsContent>;
  /** The period of the address: its control in the header, and what an empty period says. */
  periodFilter?: PeriodFilter | undefined;
  /** Runs that changed while the list was open: marked New or Updated. */
  fresh?: Readonly<Record<string, RunsMark>>;
  /** The runs picked for Compare. */
  selected?: readonly string[];
  /** The app's select mode is on. */
  selecting?: boolean;
  /** How many picked runs a refresh took out of the list, not yet acknowledged. */
  dropped?: number;
  /** The run shown beside the list (tablet). */
  openId?: string | null;
  /** The run's own screen, beside the list on a tablet. */
  detail?: ReactNode;
  confirmDelete?: boolean;
  deleting?: boolean;
  loadingMore?: boolean;
  moreFailed?: boolean;
  /** The filters and the sort of a narrow list are folded away until asked for. */
  filtersOpen?: boolean;
  /** The filters and sort the person has asked for, which the controls show while the answer is still on its
   * way. Left out, the controls show those of the loaded page. */
  asked?: Pick<RunsContent, "filters" | "sort"> | undefined;
  onFilter: (filters: Partial<RunsFilters>) => void;
  onToggleFilters: () => void;
  onClearFilters: () => void;
  onSortColumn: (key: string) => void;
  onSortBy: (sort: RunsSort) => void;
  onPage: (page: number) => void;
  /** The rows of a page, from the footer of the PC's table. */
  onPageSize?: ((size: number) => void) | undefined;
  onMore: () => void;
  onToggle: (id: string) => void;
  onClearSelection: () => void;
  onStartSelect: () => void;
  onEndSelect: () => void;
  onDismissNote: () => void;
  onCompare: () => void;
  onAskDelete: () => void;
  /** Delete one run, from its row menu: the dialog names only it, and what is picked stays picked. */
  onAskDeleteOf?: ((id: string) => void) | undefined;
  /** The runs the delete dialog is about, when it is not the picked ones. */
  deleteIds?: readonly string[] | null | undefined;
  onConfirmDelete: () => void;
  onCancelDelete: () => void;
  onOpen: (id: string) => void;
  onRetry: () => void;
  /** Go to an address of this app: Alpha Studio, the book form. */
  onAddress: (address: string) => void;
}

export { KIND_OPTIONS, STATE_OPTIONS, kindLine, lineOf } from "./runsWords";

/** A tablet keeps a list that has rows in its own column, with the run beside it (or a line that says where it will be). */
function inColumn(props: RunsViewProps, device: Pick<Device, "platform" | "widthClass">): boolean {
  const rows = (props.state.data?.page.items.length ?? 0) > 0 && props.state.status !== "empty";
  return device.platform === "app" && device.widthClass !== "phone" && (Boolean(props.detail) || rows);
}

export function RunsView(props: RunsViewProps) {
  const device = useDevice();
  const { widthClass } = device;
  const list = device.platform === "app" ? <AppRuns {...props} /> : <RunsList {...props} />;
  if (inColumn(props, device)) {
    return (
      <ListDetail
        widthClass={widthClass}
        list={list}
        detail={props.detail ? <PaneProvider focused={false}>{props.detail}</PaneProvider> : undefined}
        placeholder={
          <PaneProvider focused={false}>
            <EmptyState icon="runs" title="Open a run">
              <Text tone="muted">Its metrics, curves and trades show here.</Text>
            </EmptyState>
          </PaneProvider>
        }
      />
    );
  }
  return list;
}

function RunsList(props: RunsViewProps) {
  const { state, onRetry } = props;
  const now = useNow();
  const columns = useRunColumns();
  const data = state.data;
  const loading = state.status === "loading";
  const failed = !loading && !data;
  const empty = state.status === "empty";
  const aside = (
    <>
      {state.stale && !state.error ? <Spinner label="Updating the runs" /> : null}
      {props.periodFilter?.control}
      <Button label="New book backtest" icon="layers" variant="secondary" onPress={() => props.onAddress("/research/runs/book")} />
    </>
  );

  if (empty) {
    return (
      <Screen title="Runs" aside={aside}>
        <EmptyState icon="runs" title="No runs yet" action={{ label: "Open Alpha Studio", onPress: () => props.onAddress("/research/alphas") }}>
          <Text tone="muted">Start a backtest from Alpha Studio. Each run you start appears here with its metrics and curves.</Text>
        </EmptyState>
      </Screen>
    );
  }

  let subtitle = loading ? "Loading the runs" : undefined;
  if (data) {
    const counted = data.page.total === 0 ? "No runs match" : `${plural(data.page.total, "run")}${hasFilters(data.filters) ? " match" : ""}`;
    subtitle = `${counted}. Updated ${formatAgo(state.fetched_at, now)}.`;
  }
  const banner = failed ? (
    <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: onRetry }}>
      {errorText(state)}
    </Notice>
  ) : state.stale && state.error ? (
    <Notice tone="warning" title="The runs could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
      {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
    </Notice>
  ) : null;
  const { periodFilter } = props;
  const filtered = data !== null && hasFilters(data.filters);
  const nothing = failed ? (
    <Text tone="muted">Nothing was read yet.</Text>
  ) : data?.page.total === 0 && periodFilter?.narrowing && periodFilter.onWiden ? (
    <EmptyState
      icon="clock"
      title={`No runs in the ${periodSentence(periodFilter.period)}`}
      action={{ label: "Widen the period", onPress: periodFilter.onWiden, variant: "secondary" }}
      secondaryAction={filtered ? { label: "Clear filters", onPress: props.onClearFilters } : undefined}
    >
      <Text tone="muted">
        {filtered
          ? "Runs are filtered by when they ran. Widen the period or clear the filters to see more."
          : "Runs are filtered by when they ran. Widen the period to see more."}
      </Text>
    </EmptyState>
  ) : (
    <EmptyState icon="search" title="No runs match these filters" action={{ label: "Clear filters", onPress: props.onClearFilters, variant: "secondary" }}>
      <Text tone="muted">Change the search or a filter, or clear them to see every run.</Text>
    </EmptyState>
  );
  const running = data?.page.items.filter((run) => run.state === "running").length ?? 0;
  return (
    <Screen title="Runs" {...(subtitle ? { subtitle } : {})} aside={aside}>
      <Stack gap={2}>
        <RunsToolbar {...props} data={data} columns={columns} />
        {(props.asked ?? data)?.filters.kind === "paper" ? (
          <Notice tone="info" title="A paper session is not stored as a run yet" icon="paper">
            The list shows the session the app holds now, with its result so far. Open it to see the alpha or the strategy it runs.
          </Notice>
        ) : null}
        <Changes fresh={props.fresh ?? {}} running={running} />
        <RunsTable {...props} data={data} columns={columns} loading={loading} banner={banner} empty={nothing} />
      </Stack>
      {props.confirmDelete ? <DeleteDialog {...props} /> : null}
    </Screen>
  );
}

export function errorText(state: ScreenState<RunsContent>): ReactNode {
  const error = state.error;
  if (!error) {
    return "The server did not answer.";
  }
  return (
    <Stack gap={2}>
      <Text>{error.message}</Text>
      {error.problems.map((problem) => (
        <Text key={`${problem.field}:${problem.message}`} size="sm" tone="muted">{`${problem.field}: ${problem.message}`}</Text>
      ))}
    </Stack>
  );
}

export function DroppedNote(props: RunsViewProps & { count: number; limit: number }) {
  const dropped = props.dropped ?? 0;
  return (
    <Notice
      tone="warning"
      title={dropped === 1 ? "1 selected run is no longer in the list." : `${formatCount(dropped)} selected runs are no longer in the list.`}
      action={{ label: "Dismiss", onPress: props.onDismissNote, variant: "secondary" }}
    >
      {`${dropped === 1 ? "It was" : "They were"} removed, so ${dropped === 1 ? "it is" : "they are"} not picked any more. ${props.count} of ${props.limit} selected.`}
    </Notice>
  );
}

export function Changes({ fresh, running }: { fresh: Readonly<Record<string, RunsMark>>; running: number }) {
  const added = Object.values(fresh).filter((mark) => mark === "new").length;
  const updated = Object.values(fresh).filter((mark) => mark === "updated").length;
  if (added === 0 && updated === 0) {
    return running > 0 ? <Text size="sm" tone="muted" announce>{`${plural(running, "run")} running. Progress updates every 10 s.`}</Text> : null;
  }
  const parts = [added > 0 ? `${plural(added, "new run")}` : null, updated > 0 ? `${plural(updated, "run")} updated` : null].filter(Boolean);
  return (
    <Notice tone="info" title={`${parts.join(" and ")} since you opened this list`} icon="refresh">
      {running > 0 ? `${plural(running, "run")} still running. Progress updates every 10 s.` : "Nothing is running now."}
    </Notice>
  );
}

function DeleteDialog(props: RunsViewProps) {
  const ids = props.deleteIds ?? props.selected ?? [];
  const word = plural(ids.length, "run");
  return (
    <Dialog
      title={`Delete ${word}?`}
      tone="danger"
      icon="trash"
      onClose={props.onCancelDelete}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={props.onCancelDelete} />
          <Button label={`Delete ${word}`} variant="danger" busy={props.deleting === true} onPress={props.onConfirmDelete} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>This removes the runs with their curves and trades from this computer. The alphas and datasets stay. It cannot be undone.</Text>
        <Text variant="mono" size="sm" tone="muted">{ids.join(", ")}</Text>
      </Stack>
    </Dialog>
  );
}
