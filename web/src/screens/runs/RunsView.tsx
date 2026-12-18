import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { Run, RunKind, RunState, RunsFilters, RunsSort, RunsView as RunsContent } from "../../design/contract/runs";
import {
  Badge,
  Button,
  Dialog,
  EmptyState,
  ListDetail,
  Notice,
  PaneProvider,
  ProgressBar,
  Screen,
  Select,
  Skeleton,
  Spinner,
  Stack,
  Table,
  Text,
  Toolbar,
  useDevice,
  type Column,
  type Device,
} from "../../design/primitives";
import { storeTotalOf, type PeriodFilter } from "../research-home/periodLists";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount, formatDuration, plural } from "../shared/format";
import { AppRuns } from "./AppRuns";
import { KIND_WORD, MARK_WORD, STATE_TONE, STATE_WORD, metricOf, type RunsMark } from "./format";
import { metricColumns } from "./metricColumns";
import { COMPARE_LIMIT, MIN_COMPARE, hasFilters, pageCount } from "./runsModel";

// S-08: the list of runs (Spec 16 section 18.8). A pure view of its state: the PC adds sort headers (the columns
// `runs list --sort` takes: alpha, dataset and created), the picks for Compare and delete; the phone and tablet draw their list in AppRuns, and a tablet shows the run it
// opened beside the list.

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
  onMore: () => void;
  onToggle: (id: string) => void;
  onClearSelection: () => void;
  onStartSelect: () => void;
  onEndSelect: () => void;
  onDismissNote: () => void;
  onCompare: () => void;
  onAskDelete: () => void;
  onConfirmDelete: () => void;
  onCancelDelete: () => void;
  onOpen: (id: string) => void;
  onRetry: () => void;
  /** Go to an address of this app: Alpha Studio, the book form. */
  onAddress: (address: string) => void;
}

export const STATE_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All statuses" },
  ...(["running", "succeeded", "failed", "cancelled"] as const).map((state) => ({ value: state, label: STATE_WORD[state] })),
];

export const KIND_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All kinds" },
  ...(["backtest", "optimization"] as const).map((kind) => ({ value: kind, label: KIND_WORD[kind] })),
];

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
  const data = state.data;

  if (state.status === "loading") {
    return (
      <Screen title="Runs" subtitle="Loading the runs">
        <Skeleton label="Loading the filters" shape="rows" rows={2} />
        <Skeleton label="Loading the runs" shape="table" rows={8} slow={state.slow} />
      </Screen>
    );
  }
  if ((state.status === "error" && !data) || !data) {
    return (
      <Screen title="Runs">
        <Notice tone="danger" title="The runs did not load" action={{ label: "Try again", onPress: onRetry }}>
          {errorText(state)}
        </Notice>
      </Screen>
    );
  }

  const { page, filters, sort } = data;
  const filtered = hasFilters(filters);
  const pages = pageCount(data);
  const counted = page.total === 0 ? "No runs match" : `${plural(page.total, "run")}${filtered ? " match" : ""}`;
  const paged = page.total > 0 ? `, page ${formatCount(page.page)} of ${formatCount(pages)}` : "";
  const subtitle = state.status === "empty" ? undefined : `${counted}${paged}. Updated ${formatAgo(state.fetched_at, now)}.`;
  const aside = (
    <>
      {state.stale && !state.error ? <Spinner label="Updating the runs" /> : null}
      {props.periodFilter?.control}
    </>
  );

  if (state.status === "empty" && props.periodFilter?.narrowing && storeTotalOf(page) !== 0) {
    return (
      <Screen title="Runs" aside={aside}>
        {props.periodFilter.empty}
      </Screen>
    );
  }
  if (state.status === "empty") {
    return (
      <Screen title="Runs" aside={aside}>
        <EmptyState icon="runs" title="No runs yet" action={{ label: "Open Alpha Studio", onPress: () => props.onAddress("/research/alphas") }}>
          <Text tone="muted">Start a backtest from Alpha Studio. Each run you start appears here with its metrics and curves.</Text>
        </EmptyState>
      </Screen>
    );
  }

  const running = page.items.filter((run) => run.state === "running").length;
  return (
    <Screen title="Runs" {...(subtitle ? { subtitle } : {})} aside={aside}>
      {state.stale && state.error ? (
        <Notice
          tone="warning"
          title="The runs could not be refreshed"
          action={{ label: "Try again", onPress: onRetry }}
        >
          {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      <Stack direction="row" gap={3} align="center" justify="between" wrap>
        <Filters {...props} data={data} />
        {(props.selected?.length ?? 0) > 0 ? <SelectionBar {...props} /> : null}
      </Stack>
      <Changes fresh={props.fresh ?? {}} running={running} />
      {page.items.length === 0 ? (
        <EmptyState
          icon="search"
          title="No runs match these filters"
          action={{ label: "Clear filters", onPress: props.onClearFilters, variant: "secondary" }}
        >
          <Text tone="muted">Change a filter, or clear them to see every run.</Text>
        </EmptyState>
      ) : (
        <>
          <RunsTable {...props} runs={page.items} sort={sort} />
          <Pager {...props} data={data} pages={pages} />
        </>
      )}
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

function Filters(props: RunsViewProps & { data: RunsContent }) {
  const { data, onFilter, onClearFilters } = props;
  const { filters } = props.asked ?? data;
  const alphas = filters.alpha !== null && !data.alphas.includes(filters.alpha) ? [filters.alpha, ...data.alphas] : data.alphas;
  // A profile or a dataset filter comes from a link and has no control here: it is said in words.
  const linked = [filters.profile ? `profile ${filters.profile}` : null, filters.dataset ? `dataset ${filters.dataset}` : null].filter(Boolean).join(", ");
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Select
        inline
        label="Alpha"
        value={filters.alpha ?? ""}
        options={[{ value: "", label: "All alphas" }, ...alphas.map((name) => ({ value: name, label: name }))]}
        onChange={(value) => onFilter({ alpha: value === "" ? null : value })}
      />
      <Select inline label="Status" value={filters.state ?? ""} options={STATE_OPTIONS} onChange={(value) => onFilter({ state: value === "" ? null : (value as RunState) })} />
      <Select inline label="Kind" value={filters.kind ?? ""} options={KIND_OPTIONS} onChange={(value) => onFilter({ kind: value === "" ? null : (value as RunKind) })} />
      {linked ? <Text size="sm" tone="muted">{`Only ${linked}`}</Text> : null}
      {hasFilters(filters) ? <Button size="sm" variant="ghost" icon="close" label="Clear filters" onPress={onClearFilters} /> : null}
    </Stack>
  );
}

function SelectionBar(props: RunsViewProps) {
  const count = props.selected?.length ?? 0;
  const full = count >= COMPARE_LIMIT;
  return (
    <Toolbar
      label="Selected runs"
      end={
        <>
          <Text weight="medium" variant="number">{`${count} of ${COMPARE_LIMIT} selected`}</Text>
          {count < MIN_COMPARE ? <Text tone="muted" size="sm">Pick two runs to compare.</Text> : null}
          {full ? <Text tone="warning" size="sm">That is the most Compare takes. Unselect a run to pick another.</Text> : null}
          <Button label="Compare" icon="chart" disabled={count < MIN_COMPARE} onPress={props.onCompare} context={`${count} runs`} />
          <Button label="Delete" icon="trash" variant="secondary" onPress={props.onAskDelete} context={`${count} runs`} />
          <Button label="Clear selection" variant="ghost" onPress={props.onClearSelection} />
        </>
      }
    />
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

function RunsTable(props: RunsViewProps & { runs: Run[]; sort: RunsSort }) {
  const { runs, sort, fresh = {}, selected = [] } = props;
  const now = useNow();
  const columns: Column<Run>[] = [
    {
      key: "id",
      header: "Run",
      primary: true,
      keep: true,
      cell: (run) => {
        const name = (
          <Stack direction="row" gap={2} align="center" wrap>
            <Text variant="mono" weight="medium" nowrap>{run.id}</Text>
            {fresh[run.id] ? <Badge label={MARK_WORD[fresh[run.id] ?? "new"]} tone="info" /> : null}
            {run.book ? <Badge label="Book" quiet /> : null}
          </Stack>
        );
        // Under the id, not beside it: a column as wide as both would take the room of the metrics.
        return run.kind === "optimization" ? (
          <Stack gap={0} align="start">
            {name}
            <Text size="xs" tone="muted">{kindLine(run)}</Text>
          </Stack>
        ) : (
          name
        );
      },
    },
    {
      key: "alpha",
      header: "Alpha",
      sortable: true,
      keep: true,
      cell: (run) => (
        <Button label={run.alpha} variant="link" context="in the Alpha library" onPress={() => props.onAddress(`/research/alphas?alpha=${encodeURIComponent(run.alpha)}`)} />
      ),
    },
    // A narrow pane leaves it out.
    { key: "dataset", header: "Dataset", sortable: true, hideBelow: "wide", keep: true, cell: (run) => <Text size="sm">{run.dataset}</Text> },
    { key: "state", header: "Status", cell: (run) => <StateCell run={run} now={now} /> },
    // The metrics line (Spec 16 section 17.5): five columns.
    ...metricColumns<Run>(lineOf),
    { key: "trades", header: "Trades", align: "end", cell: (run) => <Text variant="number">{run.book ? EMPTY : formatCount(metricOf(run, "trades"))}</Text> },
    { key: "created", header: "Created", sortable: true, cell: (run) => <Text size="sm" tone="muted" nowrap>{formatAgo(run.created, now)}</Text> },
  ];
  return (
    <Table
      label="Runs"
      columns={columns}
      rows={runs}
      rowKey={(run) => run.id}
      dense
      onOpen={(run: Run) => props.onOpen(run.id)}
      openLabel={(run) => `Open run ${run.id}`}
      highlight={(run) => fresh[run.id] !== undefined}
      sort={{ key: sort.key, asc: sort.asc, onSort: props.onSortColumn }}
      selection={{
        selected,
        onToggle: props.onToggle,
        rowLabel: (run: Run) => `Select run ${run.id} for Compare`,
        limit: COMPARE_LIMIT,
      }}
    />
  );
}

/** A row's metrics as the line reads them. An optimization is a search, not a result: its steps have the lines. */
export function lineOf(run: Run) {
  return run.kind === "optimization" ? null : run.metrics;
}

/** What kind of run it is. */
export function kindLine(run: Run): string {
  if (run.book) {
    return `Book of ${run.book.legs} legs`;
  }
  const combinations = metricOf(run, "combinations");
  return run.kind === "optimization" && combinations !== null
    ? `Optimization, ${plural(combinations, "step")}`
    : KIND_WORD[run.kind];
}

function StateCell({ run, now }: { run: Run; now: Date }) {
  return (
    <Stack gap={0}>
      <Stack direction="row" align="center">
        <Badge label={STATE_WORD[run.state]} tone={STATE_TONE[run.state]} dot />
      </Stack>
      {run.state === "running" ? (
        <Stack gap={1}>
          <Stack direction="row" gap={2} align="center">
            <ProgressBar label={`Progress of run ${run.id}`} value={(run.progress ?? 0) / 100} />
            <Text variant="number" size="sm">{`${run.progress ?? 0} %`}</Text>
          </Stack>
          <Text size="sm" tone="muted">{`${formatDuration(now.getTime() - new Date(run.created).getTime())} elapsed`}</Text>
        </Stack>
      ) : null}
      {run.state === "failed" && run.error ? <Text size="sm" tone="danger" truncate>{run.error}</Text> : null}
    </Stack>
  );
}

function Pager(props: RunsViewProps & { data: RunsContent; pages: number }) {
  const { data, pages } = props;
  const { page } = data;
  const first = (page.page - 1) * page.page_size + 1;
  const shown = page.items.length;
  // The whole pager sits at the start of its line: the bottom right corner of the workspace holds the chat's
  // button, which would cover Next when the list ends there.
  return (
    <Toolbar
      label="Pages"
      start={
        <>
          <Button label="Previous" variant="secondary" size="sm" disabled={page.page <= 1} onPress={() => props.onPage(page.page - 1)} context="page" />
          <Text variant="number" size="sm">{`Page ${formatCount(page.page)} of ${formatCount(pages)}`}</Text>
          <Button label="Next" variant="secondary" size="sm" disabled={page.page >= pages} onPress={() => props.onPage(page.page + 1)} context="page" />
          <Text size="sm" tone="muted" variant="number">{`Rows ${formatCount(first)} to ${formatCount(first + shown - 1)} of ${formatCount(page.total)}`}</Text>
        </>
      }
    />
  );
}

function DeleteDialog(props: RunsViewProps) {
  const ids = props.selected ?? [];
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
