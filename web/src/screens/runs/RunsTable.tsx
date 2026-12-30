import type { ReactNode } from "react";
import type { Run, RunKind, RunState, RunsView as RunsContent } from "../../design/contract/runs";
import {
  CellLine,
  CellLink,
  CellText,
  DataTable,
  ListToolbar,
  StatusChip,
  useColumnChoice,
  type DataColumn,
  type StatusTone,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount, formatDateTime, formatDuration, plural } from "../shared/format";
import { MARK_WORD, STATE_TONE, metricOf } from "./format";
import { listMetricColumns } from "./metricColumns";
import { COMPARE_LIMIT, MIN_COMPARE, PAGE_SIZES, SORT_CHOICES, canCompare, hasFilters, sortChoiceOf } from "./runsModel";
import type { RunsViewProps } from "./RunsView";
import { KIND_OPTIONS, STATE_OPTIONS, kindLine, lineOf, stateWord } from "./runsWords";

// The list of runs on the PC in the list pattern (UX-05): one bar with the search (`runs list --query`), the Filter
// menu, the count, Columns and the selection; a dense table with a row menu (Compare with other runs, Open its alpha,
// Delete), the reason of a failed run behind its status, and a footer with the pages.

export const RUN_COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "id", label: "Run", locked: true },
  { id: "alpha", label: "Alpha" },
  { id: "kind", label: "Kind" },
  { id: "data", label: "Dataset" },
  { id: "state", label: "Status" },
  { id: "total_return", label: "Return" },
  { id: "sharpe_ratio", label: "Sharpe" },
  { id: "max_drawdown", label: "MDD" },
  { id: "cost", label: "Fee rate / Turnover" },
  { id: "win_rate", label: "Win rate" },
  { id: "trades", label: "Trades" },
  { id: "created", label: "Created" },
];

const ALL_COLUMNS = RUN_COLUMNS.map((column) => column.id);

/** The columns the person keeps: one choice for the bar's Columns menu and the table. */
export function useRunColumns() {
  const choice = useColumnChoice("runs");
  return { choice, visible: choice.wanted ?? ALL_COLUMNS };
}

type RunColumns = ReturnType<typeof useRunColumns>;

export function alphaAddress(alpha: string): string {
  return `/research/alphas/${encodeURIComponent(alpha)}`;
}

export function RunsToolbar(props: RunsViewProps & { data: RunsContent | null; columns: RunColumns }) {
  const { data, columns } = props;
  const asked = props.asked ?? data;
  const filters = asked?.filters;
  const sort = asked?.sort;
  const alphas = data ? (filters?.alpha != null && !data.alphas.includes(filters.alpha) ? [filters.alpha, ...data.alphas] : data.alphas) : [];
  const picked = props.selected ?? [];
  const full = picked.length >= COMPARE_LIMIT;
  const one = (value: string | null | undefined) => (value ? [value] : []);
  return (
    <ListToolbar
      label="Search and filter the runs"
      search={{ label: "Search runs", placeholder: "Search run id, alpha, dataset or profile", value: filters?.query ?? "", onChange: (query) => props.onFilter({ query }) }}
      filters={{
        fields: [
          { id: "state", label: "Status", options: STATE_OPTIONS.filter((option) => option.value !== ""), values: one(filters?.state) },
          { id: "kind", label: "Kind", options: KIND_OPTIONS.filter((option) => option.value !== ""), values: one(filters?.kind) },
          { id: "alpha", label: "Alpha", options: alphas.map((name) => ({ value: name, label: name })), values: one(filters?.alpha) },
        ],
        // One value per field: the last one picked.
        onChange: (field, values) => {
          const value = values[values.length - 1] ?? null;
          if (field === "state") {
            props.onFilter({ state: value as RunState | null });
          } else if (field === "kind") {
            props.onFilter({ kind: value as RunKind | null });
          } else {
            props.onFilter({ alpha: value });
          }
        },
        onClear: props.onClearFilters,
        // A profile or a dataset filter comes from a link and has no menu entry: it is a chip that can be taken off.
        linked: [
          ...(filters?.profile ? [{ id: "profile", label: `Profile: ${filters.profile}`, onRemove: () => props.onFilter({ profile: null }) }] : []),
          ...(filters?.dataset ? [{ id: "dataset", label: `Dataset: ${filters.dataset}`, onRemove: () => props.onFilter({ dataset: null }) }] : []),
        ],
      }}
      sort={
        sort
          ? {
              value: sortChoiceOf(sort),
              options: SORT_CHOICES,
              onChange: (value) => {
                const choice = SORT_CHOICES.find((candidate) => candidate.value === value);
                if (choice) {
                  props.onSortBy(choice.sort);
                }
              },
            }
          : undefined
      }
      count={data ? (hasFilters(data.filters) ? `${formatCount(data.page.total)} runs` : plural(data.page.total, "run")) : undefined}
      columns={{
        items: RUN_COLUMNS,
        visible: columns.visible,
        noRoom: columns.choice.noRoom,
        onToggle: (id) => columns.choice.toggle(id, ALL_COLUMNS),
        onReset: columns.choice.reset,
      }}
      selection={
        picked.length > 0
          ? {
              count: picked.length,
              note: picked.length < MIN_COMPARE ? "Pick two runs to compare." : full ? `That is the most Compare takes (${COMPARE_LIMIT}).` : `Compare takes up to ${COMPARE_LIMIT}.`,
              actions: [
                { id: "compare", label: "Compare", icon: "chart", disabled: picked.length < MIN_COMPARE, onPress: props.onCompare },
                { id: "delete", label: "Delete", icon: "trash", danger: true, onPress: props.onAskDelete },
              ],
              onClear: props.onClearSelection,
            }
          : undefined
      }
    />
  );
}

/** The figures of the metrics line that `runs list --sort` takes; Trades is a column of its own. */
const FIGURE_SORTS = ["total_return", "sharpe_ratio", "max_drawdown"] as const;

const STATE_ICON = { running: "play", succeeded: "check", failed: "alert", cancelled: "stop" } as const;

function runColumns(props: RunsViewProps, now: Date): DataColumn<Run>[] {
  const fresh = props.fresh ?? {};
  return [
    {
      id: "id",
      label: "Run",
      priority: 1,
      minWidth: 160,
      primary: true,
      title: (run) => `${run.id}, ${kindLine(run)}`,
      render: (run, cell) => (
        <CellLine>
          <CellLink mono onPress={() => props.onOpen(run.id)} tab={cell.tab} label={`Open run ${run.id}`}>
            {run.id}
          </CellLink>
          {fresh[run.id] ? <StatusChip label={MARK_WORD[fresh[run.id] ?? "new"]} tone="info" icon="sparkles" /> : null}
        </CellLine>
      ),
    },
    {
      id: "alpha",
      label: "Alpha",
      priority: 1,
      minWidth: 120,
      sortable: true,
      title: (run) => run.alpha,
      render: (run, cell) => (
        <CellLink tab={cell.tab} label={`Open alpha ${run.alpha}`} onPress={() => props.onAddress(alphaAddress(run.alpha))}>
          {run.alpha}
        </CellLink>
      ),
    },
    {
      id: "kind",
      label: "Kind",
      priority: 2,
      width: 188,
      title: kindLine,
      render: (run) => (
        <CellText tone="muted" icon={run.book ? "layers" : run.kind === "optimization" ? "optimize" : run.kind === "paper" ? "paper" : "chart"}>
          {kindLine(run)}
        </CellText>
      ),
    },
    { id: "data", label: "Dataset", priority: 3, width: 190, sortable: true, title: (run) => run.dataset, render: (run) => <CellText mono>{run.dataset}</CellText> },
    {
      id: "state",
      label: "Status",
      priority: 1,
      width: 148,
      title: (run) => (run.state === "running" ? `${formatDuration(now.getTime() - new Date(run.created).getTime())} elapsed` : undefined),
      render: (run, cell) => (
        <CellLine>
          <StatusChip
            label={stateWord(run)}
            tone={STATE_TONE[run.state] === "default" ? "muted" : (STATE_TONE[run.state] as StatusTone)}
            icon={STATE_ICON[run.state]}
            {...(run.state === "failed" && run.error ? { reason: run.error, reasonTitle: "Why it failed" } : {})}
            tab={cell.tab}
          />
          {run.state === "running" && run.kind !== "paper" ? <CellText number tone="muted">{`${run.progress ?? 0} %`}</CellText> : null}
        </CellLine>
      ),
    },
    ...listMetricColumns<Run>(lineOf, { sortable: FIGURE_SORTS }),
    { id: "trades", label: "Trades", align: "end", priority: 3, width: 72, sortable: true, render: (run) => <CellText number>{run.book ? EMPTY : formatCount(metricOf(run, "trades"))}</CellText> },
    { id: "created", label: "Created", align: "end", priority: 2, width: 100, sortable: true, title: (run) => formatDateTime(run.created), render: (run) => <CellText tone="muted">{formatAgo(run.created, now)}</CellText> },
  ];
}

/** The sort keys of `runs list --sort` by the id of their column. */
const SORT_KEY: Readonly<Record<string, string>> = {
  alpha: "alpha",
  data: "dataset",
  created: "created",
  total_return: "total_return",
  sharpe_ratio: "sharpe_ratio",
  max_drawdown: "max_drawdown",
  trades: "trades",
};

export function RunsTable(props: RunsViewProps & { data: RunsContent | null; columns: RunColumns; loading: boolean; banner: ReactNode; empty: ReactNode }) {
  const { data, columns, fresh = {}, selected = [] } = props;
  const now = useNow();
  const runs = data?.page.items ?? [];
  const sort = (props.asked ?? data)?.sort ?? { key: "created", asc: false };
  const size = data?.page.page_size ?? 20;
  const full = selected.length >= COMPARE_LIMIT;
  // Compare takes at most COMPARE_LIMIT runs: past it a run that is not picked cannot be.
  // A paper session is no stored run: it is neither compared nor deleted here.
  const paper = new Set(runs.filter((run) => run.kind === "paper").map((run) => run.id));
  const blocked = (id: string) => paper.has(id) || (!selected.includes(id) && full);
  const sortColumn = Object.entries(SORT_KEY).find(([, key]) => key === sort.key)?.[0] ?? null;
  return (
    <DataTable
      label="Runs"
      columns={runColumns(props, now)}
      rows={runs}
      rowKey={(run) => run.id}
      choice={columns.choice}
      loading={props.loading}
      slow={props.state.slow}
      banner={props.banner}
      empty={props.empty}
      onOpen={(run) => props.onOpen(run.id)}
      openLabel={(run) => `Open run ${run.id}`}
      fresh={(run) => fresh[run.id] !== undefined}
      current={props.openId ?? null}
      sort={{ key: sortColumn, asc: sort.asc, onSort: (column) => props.onSortColumn(SORT_KEY[column] ?? column) }}
      selection={{
        selected,
        onToggle: props.onToggle,
        rowLabel: (id) => `Select run ${id} for Compare`,
        disabled: blocked,
        onClear: props.onClearSelection,
      }}
      rowMenu={(run) => [
        {
          id: "verbs",
          items: [
            { id: "compare", label: "Compare with other runs", icon: "chart", disabled: !canCompare(run) || blocked(run.id) },
            { id: "alpha", label: "Open its alpha", icon: "flask" },
            ...(run.kind === "paper" ? [] : [{ id: "delete", label: "Delete", icon: "trash" as const, danger: true }]),
          ],
        },
      ]}
      onRowAction={(run, action) => {
        if (action === "compare") {
          if (!selected.includes(run.id)) {
            props.onToggle(run.id);
          }
        } else if (action === "alpha") {
          props.onAddress(alphaAddress(run.alpha));
        } else if (action === "delete") {
          props.onAskDeleteOf?.(run.id);
        }
      }}
      copyId={(run) => run.id}
      footer={data && data.page.total > 0 ? { page: data.page.page, pageSize: size, pageSizes: PAGE_SIZES, total: data.page.total, onPage: props.onPage, ...(props.onPageSize ? { onPageSize: props.onPageSize } : {}), noun: "runs" } : undefined}
    />
  );
}
