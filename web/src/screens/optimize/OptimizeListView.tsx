import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { OptimizeState } from "../../design/contract/optimize";
import {
  Button,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  Dialog,
  EmptyState,
  ListToolbar,
  Notice,
  ParamChips,
  Screen,
  Select,
  Spinner,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type StatusTone,
} from "../../design/primitives";
import type { PeriodFilter } from "../research-home/periodLists";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount, formatDateTime, formatDuration, formatRatio, plural } from "../shared/format";
import { alphaOptimizeAddress, runAddress } from "./address";
import { STATE_TONE, STATE_WORD, humanize } from "./format";
import { figureOf, hasListFilters, type ListModel } from "./list";
import { FIGURES, figureText, paramTexts } from "./trials";
import type { OptimizeListQuery, OptimizeRunRow } from "./types";

// The Optimize tab of Research (/research/optimize): every optimization of the period as the one dense list. A row is a
// run: its id, alpha, start, the size of its grid, its status, the parameters of its best trial and the best trial's
// figures on the test side, best test Sharpe ratio first. More figures (the train Sharpe ratio, the objective on each side,
// profile, time taken) are behind Columns. A row opens the run's trials at /research/optimize/:id. "New optimize" asks for
// an alpha and opens its Optimize tab; the period of Research is a chip of the bar.

export interface OptimizeListViewProps {
  state: ScreenState<ListModel>;
  /** The filters, sort and page the person asked for: the controls show them while the answer is on its way. */
  query: OptimizeListQuery;
  askingNew: boolean;
  /** The alpha picked in the "New optimize" question. */
  newAlpha: string;
  periodFilter?: PeriodFilter | undefined;
  onFilter: (change: Partial<Pick<OptimizeListQuery, "alpha" | "query">>) => void;
  onSortColumn: (key: string) => void;
  onSortBy: (key: string, asc: boolean) => void;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
  onAskNew: () => void;
  onNewAlpha: (alpha: string) => void;
  onCancelNew: () => void;
  onRetry: () => void;
  /** Go to an address of this app. */
  onOpen: (address: string) => void;
  /** The optimizer methods, under the list (UX11-19). */
  plugins?: ReactNode | undefined;
  /** The Research period the list holds, as a chip of the bar; removing it shows all time. Null: all time. */
  periodChip?: { label: string; onRemove: () => void } | null | undefined;
}

const STATUS_ICON: Record<OptimizeState, "play" | "check" | "alert" | "stop"> = {
  running: "play",
  succeeded: "check",
  failed: "alert",
  cancelled: "stop",
};

export const LIST_COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "id", label: "Run", locked: true },
  { id: "alpha", label: "Alpha" },
  { id: "started", label: "Started" },
  { id: "trials", label: "Trials" },
  { id: "state", label: "Status" },
  { id: "params", label: "Best parameters" },
  { id: "sharpe_ratio", label: "Test Sharpe ratio" },
  { id: "total_return", label: "Test Return" },
  { id: "max_drawdown", label: "Test MDD" },
  { id: "win_rate", label: "Test Win rate" },
  { id: "train_sharpe_ratio", label: "Train Sharpe ratio" },
  { id: "objective_test", label: "Best objective, test" },
  { id: "objective_train", label: "Best objective, train" },
  { id: "objective", label: "Objective" },
  { id: "profile", label: "Profile" },
  { id: "duration", label: "Took" },
];

const SORT_CHOICES = [
  { value: "sharpe_ratio:desc", label: "Test Sharpe ratio, highest first", key: "sharpe_ratio", asc: false },
  { value: "total_return:desc", label: "Test Return, highest first", key: "total_return", asc: false },
  { value: "started:desc", label: "Newest first", key: "started", asc: false },
  { value: "started:asc", label: "Oldest first", key: "started", asc: true },
  { value: "objective_test:desc", label: "Best objective on test, highest first", key: "objective_test", asc: false },
  { value: "trials:desc", label: "Trials, most first", key: "trials", asc: false },
  { value: "id:asc", label: "Run, A to Z", key: "id", asc: true },
];

export function OptimizeListView(props: OptimizeListViewProps) {
  const { state, query, onRetry, periodFilter } = props;
  const now = useNow();
  const data = state.data;
  const loading = state.status === "loading";
  const failed = !loading && !data;
  const empty = state.status === "empty";
  const aside = (
    <>
      {state.stale && !state.error ? <Spinner label="Updating the optimizations" /> : null}
      {periodFilter?.control}
      <Button label="New optimize" icon="plus" variant="primary" onPress={props.onAskNew} popup="dialog" />
    </>
  );
  let subtitle: string | undefined;
  if (loading) {
    subtitle = "Loading the optimizations";
  } else if (data && !empty) {
    const filtered = hasListFilters(query);
    const counted = data.page.total === 0 ? "No optimizations match" : `${plural(data.page.total, "optimization")}${filtered ? " match" : ""}`;
    subtitle = `${counted}. Updated ${formatAgo(state.fetched_at, now)}.`;
  }
  const dialog = props.askingNew ? <NewDialog {...props} alphas={data?.alphas ?? []} /> : null;
  if (empty) {
    return (
      <Screen title="Optimize" aside={aside}>
        <EmptyState icon="optimize" title="No optimizations yet" action={{ label: "Open the alphas", onPress: () => props.onOpen("/research/alphas"), variant: "secondary" }}>
          <Text tone="muted">An optimization searches the parameters of an alpha on a grid. Start one from the Optimize tab of an alpha; each run appears here with its best trial.</Text>
        </EmptyState>
        {props.plugins}
        {dialog}
      </Screen>
    );
  }
  if (data && data.page.alphas.length === 0 && periodFilter?.narrowing) {
    return (
      <Screen title="Optimize" aside={aside}>
        {periodFilter.empty}
        {dialog}
      </Screen>
    );
  }
  const banner = failed ? (
    <Notice tone="danger" title="The optimizations did not load" action={{ label: "Try again", onPress: onRetry }}>
      {state.error?.message ?? "The server did not answer."}
    </Notice>
  ) : state.stale && state.error ? (
    <Notice tone="warning" title="The optimizations could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
      {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
    </Notice>
  ) : null;
  return (
    <Screen title="Optimize" {...(subtitle ? { subtitle } : {})} aside={aside}>
      <Stack gap={2}>
        <ListTable {...props} data={data} loading={loading} banner={banner} />
        {props.plugins}
      </Stack>
      {dialog}
    </Screen>
  );
}

function statusTone(state: OptimizeState): StatusTone {
  return STATE_TONE[state] === "default" ? "muted" : (STATE_TONE[state] as StatusTone);
}

function figureColumn(figure: (typeof FIGURES)[number], side: "test" | "train", priority: 1 | 2 | 3, width: number): DataColumn<OptimizeRunRow> {
  return {
    id: side === "test" ? figure.key : `train_${figure.key}`,
    label: `${side === "test" ? "Test" : "Train"} ${figure.label}`,
    align: "end",
    priority,
    width,
    sortable: true,
    hint: side === "test" ? "Of the best trial, measured on bars the search did not see" : "Of the best trial, measured on the bars the search used",
    title: (row) => (side === "test" && row.best_params !== null && row.split.mode === "off" ? "No split: there is no test side" : undefined),
    render: (row) => {
      const value = figureOf(row, side, figure.key);
      const tone = value === null ? "muted" : figure.key === "total_return" ? (value > 0 ? "success" : value < 0 ? "danger" : undefined) : undefined;
      return (
        <CellText number tone={tone}>
          {value === null ? EMPTY : figureText(value, figure.key)}
        </CellText>
      );
    },
  };
}

function objectiveColumn(side: "test" | "train", priority: 2 | 3): DataColumn<OptimizeRunRow> {
  return {
    id: `objective_${side}`,
    label: `Best objective, ${side}`,
    align: "end",
    priority,
    width: 132,
    sortable: true,
    hint: side === "test" ? "The objective of the best trial, on bars the search did not see" : "The objective of the best trial, on the bars the search used",
    title: (row) => humanize(row.objective),
    render: (row) => {
      const value = row.best_objective[side];
      return (
        <CellText number tone={value === null ? "muted" : undefined}>
          {value === null ? EMPTY : formatRatio(value)}
        </CellText>
      );
    },
  };
}

function columnsOf(props: OptimizeListViewProps, now: Date): DataColumn<OptimizeRunRow>[] {
  const fresh = props.state.data?.fresh ?? {};
  const [ret, sharpe, drawdown, win] = FIGURES;
  return [
    {
      id: "id",
      label: "Run",
      priority: 1,
      width: 150,
      sortable: true,
      primary: true,
      title: (row) => row.id,
      render: (row, cell) => (
        <CellLine>
          <CellLink mono tab={cell.tab} label={`${row.id}, open its trials`} onPress={() => props.onOpen(runAddress(row.id))}>
            {row.id}
          </CellLink>
          {fresh[row.id] ? <StatusChip label={fresh[row.id] === "new" ? "New" : "Updated"} tone="info" icon="sparkles" /> : null}
        </CellLine>
      ),
    },
    {
      id: "alpha",
      label: "Alpha",
      priority: 1,
      width: 150,
      sortable: true,
      title: (row) => row.alpha,
      render: (row, cell) => (
        <CellLink tab={cell.tab} label={`${row.alpha}, its Optimize tab`} onPress={() => props.onOpen(alphaOptimizeAddress(row.alpha))}>
          {row.alpha}
        </CellLink>
      ),
    },
    {
      id: "started",
      label: "Started",
      align: "end",
      priority: 2,
      width: 96,
      sortable: true,
      title: (row) => formatDateTime(row.started),
      render: (row) => <CellText tone="muted">{formatAgo(row.started, now)}</CellText>,
    },
    {
      id: "trials",
      label: "Trials",
      align: "end",
      priority: 2,
      width: 72,
      sortable: true,
      hint: "The size of the grid: how many trials the run makes",
      render: (row) => <CellText number tone={row.trials === null ? "muted" : undefined}>{row.trials === null ? EMPTY : formatCount(row.trials)}</CellText>,
    },
    {
      id: "state",
      label: "Status",
      priority: 1,
      width: 172,
      sortable: true,
      render: (row, cell) => (
        <CellLine>
          <StatusChip
            label={STATE_WORD[row.state]}
            tone={statusTone(row.state)}
            icon={STATUS_ICON[row.state]}
            tab={cell.tab}
            {...(row.state === "failed" ? { reason: row.error ?? "The engine stopped without saying why. Open the run to read more.", reasonTitle: "Why it failed" } : {})}
          />
          {row.state === "running" && row.done !== null && row.trials !== null ? (
            <CellText number tone="muted">{`${formatCount(row.done)} of ${formatCount(row.trials)}`}</CellText>
          ) : null}
        </CellLine>
      ),
    },
    {
      id: "params",
      label: "Best parameters",
      priority: 2,
      minWidth: 220,
      title: (row) => (row.best_params ? paramTexts(row.best_params).join(", ") : undefined),
      render: (row) => <ParamChips items={row.best_params ? paramTexts(row.best_params) : []} />,
    },
    figureColumn(sharpe, "test", 1, 124),
    figureColumn(ret, "test", 2, 98),
    figureColumn(drawdown, "test", 3, 92),
    figureColumn(win, "test", 3, 108),
    figureColumn(sharpe, "train", 3, 124),
    objectiveColumn("test", 2),
    objectiveColumn("train", 3),
    { id: "objective", label: "Objective", priority: 3, width: 120, render: (row) => <CellText tone="muted">{humanize(row.objective)}</CellText> },
    { id: "profile", label: "Profile", priority: 3, width: 124, render: (row) => <CellText mono>{row.profile}</CellText> },
    {
      id: "duration",
      label: "Took",
      align: "end",
      priority: 3,
      width: 80,
      render: (row) => <CellText number tone="muted">{row.duration_ms === null ? EMPTY : formatDuration(row.duration_ms)}</CellText>,
    },
  ];
}

function ListTable(props: OptimizeListViewProps & { data: ListModel | null; loading: boolean; banner: ReactNode }) {
  const { data, query } = props;
  const now = useNow();
  const choice = useColumnChoice("optimize-runs");
  const page = data?.page;
  const columns = columnsOf(props, now);
  const wanted = choice.wanted ?? columns.map((column) => column.id);
  const alphas = data ? (query.alpha && !data.page.alphas.includes(query.alpha) ? [query.alpha, ...data.page.alphas] : data.page.alphas) : [];
  const sortValue = `${query.sort.key}:${query.sort.asc ? "asc" : "desc"}`;
  const sortOptions = SORT_CHOICES.some((choiceOf) => choiceOf.value === sortValue)
    ? SORT_CHOICES
    : [...SORT_CHOICES, { value: sortValue, label: `${LIST_COLUMNS.find((column) => column.id === query.sort.key)?.label ?? query.sort.key}, ${query.sort.asc ? "lowest" : "highest"} first`, key: query.sort.key, asc: query.sort.asc }];
  return (
    <>
      <ListToolbar
        label="Search and filter the optimizations"
        search={{ label: "Search optimizations", placeholder: "Search run id, alpha or parameter", value: query.query ?? "", onChange: (text) => props.onFilter({ query: text || null }) }}
        filters={{
          fields: [{ id: "alpha", label: "Alpha", options: alphas.map((name) => ({ value: name, label: name })), values: query.alpha ? [query.alpha] : [] }],
          onChange: (_field, values) => props.onFilter({ alpha: values[0] ?? null }),
          onClear: () => props.onFilter({ alpha: null, query: null }),
          // The period is Research's: its picker sets it. Here it is a chip that can be taken off.
          linked: props.periodChip ? [{ id: "period", label: props.periodChip.label, onRemove: props.periodChip.onRemove }] : [],
        }}
        sort={{
          value: sortValue,
          options: sortOptions,
          onChange: (value) => {
            const picked = sortOptions.find((choiceOf) => choiceOf.value === value);
            if (picked) {
              props.onSortBy(picked.key, picked.asc);
            }
          },
        }}
        count={page ? (hasListFilters(query) ? `${formatCount(page.total)} runs` : plural(page.total, "run")) : undefined}
        columns={{
          items: LIST_COLUMNS,
          visible: wanted,
          noRoom: choice.noRoom,
          onToggle: (id) => choice.toggle(id, LIST_COLUMNS.map((column) => column.id)),
          onReset: choice.reset,
        }}
      />
      <DataTable
        label="Optimizations"
        columns={columns}
        rows={page?.items ?? []}
        rowKey={(row) => row.id}
        choice={choice}
        loading={props.loading}
        slow={props.state.slow}
        banner={props.banner}
        empty={
          <EmptyState icon="search" title="No optimizations match these filters" action={{ label: "Clear filters", onPress: () => props.onFilter({ alpha: null, query: null }), variant: "secondary" }}>
            <Text tone="muted">Change the search or the alpha, or clear them to see every optimization of the period.</Text>
          </EmptyState>
        }
        onOpen={(row) => props.onOpen(runAddress(row.id))}
        openLabel={(row) => `Open optimization ${row.id}`}
        fresh={(row) => data?.fresh[row.id] !== undefined}
        sort={{ key: query.sort.key, asc: query.sort.asc, onSort: props.onSortColumn }}
        rowMenu={() => [
          {
            id: "verbs",
            items: [
              { id: "alpha", label: "Open its alpha's Optimize tab", icon: "flask" },
              { id: "again", label: "Change settings and start again", icon: "refresh" },
            ],
          },
        ]}
        onRowAction={(row, action) => props.onOpen(action === "again" ? alphaOptimizeAddress(row.alpha, row.id) : alphaOptimizeAddress(row.alpha))}
        copyId={(row) => row.id}
        footer={
          page && page.total > 0
            ? { page: page.page, pageSize: page.page_size, pageSizes: [20, 50, 100], total: page.total, onPage: props.onPage, onPageSize: props.onPageSize, noun: "runs" }
            : undefined
        }
      />
    </>
  );
}

function NewDialog(props: OptimizeListViewProps & { alphas: string[] }) {
  const alpha = props.newAlpha || props.alphas[0] || "";
  return (
    <Dialog
      title="New optimize"
      icon="optimize"
      onClose={props.onCancelNew}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={props.onCancelNew} />
          <Button label="Open its Optimize tab" variant="primary" disabled={alpha === ""} onPress={() => props.onOpen(alphaOptimizeAddress(alpha))} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>An optimization searches the parameters of one alpha. Pick the alpha; its Optimize tab holds the settings and Start.</Text>
        {props.alphas.length === 0 ? (
          <Text tone="muted">No alpha can be optimized yet: create one in Alphas first.</Text>
        ) : (
          <Select label="Alpha" value={alpha} options={props.alphas.map((name) => ({ value: name, label: name }))} onChange={props.onNewAlpha} />
        )}
      </Stack>
    </Dialog>
  );
}
