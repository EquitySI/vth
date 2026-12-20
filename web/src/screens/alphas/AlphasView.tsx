import type { ReactNode } from "react";
import type { LibraryRow, LibraryView } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import {
  Button,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  ListDetail,
  ListToolbar,
  Notice,
  PaneProvider,
  Screen,
  Segmented,
  Spinner,
  Stack,
  StatusChip,
  Text,
  periodSentence,
  useColumnChoice,
  useDevice,
  type DataColumn,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount, plural } from "../shared/format";
import {
  MARK_WORD,
  POOL_LIMIT,
  SORT_CHOICES,
  STATE_CHOICES,
  TABLE_PAGE_SIZES,
  counts,
  hasQuery,
  loadErrors,
  pageRows,
  sortChoiceOf,
  tagsOf,
  visibleRows,
  type AlphaState,
  type AlphasMark,
  type AlphasModel,
  type AlphasSort,
  type AlphasTab,
} from "./alphasModel";
import { AppAlphas } from "./AppAlphas";
import { listMetricColumns } from "./listColumns";
import { paramsLine } from "./format";
import { ErrorText } from "./parts";
import { datasetsShort } from "../universe-shared/resolve";

// S-04: the Alpha library (Spec 16 section 18.4). A pure view of its state. On the PC: the list pattern, with the Library |
// Pool switch, search, Filter, Sort, Columns, the auto-eval switch under View, the ticks for the pool as a selection, a
// row menu and a footer with the page size; each row holds the runs of the period of the address. A tablet shows the
// alpha it opened beside the list; a phone opens an alpha as its own screen. The phone and tablet draw their list in
// AppAlphas.

export interface AlphasViewProps {
  state: ScreenState<LibraryView>;
  /** What the person set: the search, the sort, the ticks, the tab. */
  model: AlphasModel;
  /** Alphas that changed while the list was open: marked New or Updated. */
  fresh?: Readonly<Record<string, AlphasMark>>;
  /** The alpha that is open: a dialog on the PC, the pane beside the list on a tablet. */
  detail?: ReactNode;
  /** The Pool tab (PC). */
  pool?: ReactNode;
  /** The gallery draws the menu of this alpha's row open. */
  menuOpen?: string | undefined;
  onQuery: (value: string) => void;
  onSortColumn: (key: string) => void;
  onSortBy: (sort: AlphasSort) => void;
  onMore: () => void;
  onTogglePool: (name: string) => void;
  onClearPool: () => void;
  onTab: (tab: AlphasTab) => void;
  onFilter: (filters: { state?: AlphaState | null; tags?: string[] }) => void;
  onClearFilters: () => void;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
  onOpen: (name: string) => void;
  onAutoEval: (enabled: boolean) => void;
  onRetry: () => void;
  /** Go to an address of this app: a run list, New alpha. */
  onAddress: (address: string) => void;
}

export function AlphasView(props: AlphasViewProps) {
  const { platform, widthClass } = useDevice();
  const list = platform === "app" ? <AppAlphas {...props} /> : <AlphasList {...props} />;
  if (platform === "app" && widthClass === "tablet") {
    return (
      <ListDetail
        widthClass={widthClass}
        list={list}
        detail={props.detail ? <PaneProvider focused={false}>{props.detail}</PaneProvider> : undefined}
        placeholder={
          <PaneProvider focused={false}>
            <EmptyState icon="flask" title="Pick an alpha" headingLevel={2}>
              <Text tone="muted">Its results, parameters and source show here.</Text>
            </EmptyState>
          </PaneProvider>
        }
      />
    );
  }
  return list;
}

function AlphasList(props: AlphasViewProps) {
  const { state, model } = props;
  const now = useNow();
  const data = state.data;
  const refreshing = state.stale && !state.error;

  const subtitle =
    model.tab === "library"
      ? state.status === "loading"
        ? "Loading the alphas"
        : data && state.status !== "empty"
          ? `${summary(data.items, model)}. Runs of the ${periodSentence(model.period)}. Updated ${formatAgo(state.fetched_at, now)}.`
          : undefined
      : "The correlation of the alphas ticked in the Library";
  const aside = (
    <>
      {refreshing ? <Spinner label="Updating the alphas" /> : null}
      <Button label="New alpha" icon="plus" variant="secondary" onPress={() => props.onAddress("/research/alphas/new")} />
    </>
  );

  return (
    <Screen title="Alphas" {...(subtitle ? { subtitle } : {})} aside={aside}>
      {model.tab === "pool" ? (
        <>
          <ListToolbar label="Alphas" lead={<TabSwitch {...props} />} />
          {props.pool ?? null}
        </>
      ) : (
        <LibraryPanel {...props} />
      )}
      {props.detail}
    </Screen>
  );
}

/** Library | Pool: a small segmented control at the start of the toolbar, not a second row of tabs. */
function TabSwitch(props: AlphasViewProps) {
  const { model } = props;
  return (
    <Segmented
      label="Alphas view"
      size="sm"
      value={model.tab}
      options={[
        { value: "library", label: "Library" },
        { value: "pool", label: "Pool" },
      ]}
      onChange={(value) => props.onTab(value === "pool" ? "pool" : "library")}
    />
  );
}

/** "7 alphas, 6 with a backtest": what the library holds, or how much of it a search leaves. */
export function summary(items: readonly LibraryRow[], model: AlphasModel): string {
  const { alphas, withRuns } = counts(items);
  const found = hasQuery(model) ? `${formatCount(visibleRows(items, model).matching)} of ${formatCount(alphas)} alphas match` : plural(alphas, "alpha");
  return `${found}, ${formatCount(withRuns)} with a backtest`;
}

function LibraryPanel(props: AlphasViewProps) {
  const { state, onRetry } = props;
  const loaded = state.data;
  const now = useNow();
  const items = loaded?.items ?? [];
  const failed = state.status === "error" && !loaded;
  const empty = state.status === "empty";
  const loading = state.status === "loading";
  const stale = loaded && state.stale ? state.error : null;
  const body = loaded && !empty && !failed && !loading ? pageRows(items, props.model) : null;
  // One choice of columns for the Columns menu and the table.
  const columns = useAlphaColumns();
  const rows = body?.rows ?? [];

  const banner = failed ? (
    <Notice tone="danger" title="The alphas did not load" action={{ label: "Try again", onPress: onRetry }}>
      <ErrorText error={state.error} />
    </Notice>
  ) : stale ? (
    <Notice tone="warning" title="The alphas could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
      {`${stale.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
    </Notice>
  ) : null;

  const nothing = empty ? (
    <EmptyState icon="flask" title="No alphas" action={{ label: "New alpha", onPress: () => props.onAddress("/research/alphas/new") }}>
      <Text tone="muted">Create one with New alpha. It appears here with its results once it has a backtest.</Text>
    </EmptyState>
  ) : failed ? (
    <Text tone="muted">Nothing was read yet.</Text>
  ) : (
    <EmptyState
      icon="search"
      title="No alphas match"
      action={{
        label: "Clear filters",
        onPress: () => {
          props.onQuery("");
          props.onClearFilters();
        },
        variant: "secondary",
      }}
    >
      <Text tone="muted">Search by a part of a name, a description or a tag. Clear the filters to see every alpha.</Text>
    </EmptyState>
  );

  const toolbar = <LibraryToolbar {...props} columns={columns} items={items} matching={body?.matching ?? 0} total={body?.total ?? items.length} />;
  // The toolbar stays on an empty library: the first alpha a chat writes is the one View's auto-eval evaluates.
  if (empty) {
    return (
      <Stack gap={2}>
        {toolbar}
        {nothing}
      </Stack>
    );
  }
  return (
    <Stack gap={2}>
      {toolbar}
      {loaded ? <Broken rows={loadErrors(items)} /> : null}
      <Changes fresh={props.fresh ?? {}} />
      <AlphasTable {...props} columns={columns} rows={rows} loading={loading} banner={banner} empty={nothing} body={body} total={items.length} />
    </Stack>
  );
}

/** The alphas that do not load, with the first three reasons. */
export function Broken({ rows }: { rows: readonly LibraryRow[] }) {
  if (rows.length === 0) {
    return null;
  }
  return (
    <Notice tone="warning" title={`${plural(rows.length, "alpha")} ${rows.length === 1 ? "does" : "do"} not load`}>
      <Stack gap={1}>
        {rows.slice(0, 3).map((row) => (
          <Text key={row.name} size="sm">{`${row.name}: ${row.error ?? ""}`}</Text>
        ))}
        {rows.length > 3 ? <Text size="sm" tone="muted">{`And ${formatCount(rows.length - 3)} more, each marked in the list.`}</Text> : null}
      </Stack>
    </Notice>
  );
}

/** The search, the Filter menu with its chips, the result count, Columns and View, and the pool ticks as a selection. */
function LibraryToolbar(props: AlphasViewProps & { columns: AlphaColumns; items: readonly LibraryRow[]; matching: number; total: number }) {
  const { model, items, onQuery, columns } = props;
  const tags = tagsOf(items);
  const pooled = model.pool.length;
  const without = model.pool.filter((name) => items.some((row) => row.name === name && row.metrics === null)).length;
  const notes = [
    pooled < 2 ? "Tick a second alpha to compare their returns." : null,
    pooled >= POOL_LIMIT ? "That is the most a pool takes. Untick an alpha to add another." : null,
    without > 0 ? `${plural(without, "ticked alpha")} ${without === 1 ? "has" : "have"} no backtest and ${without === 1 ? "is" : "are"} left out.` : null,
  ].filter((line) => line !== null);
  const autoEval = props.state.data?.auto_eval ?? false;
  return (
    <Stack gap={1}>
      <ListToolbar
        label="Search and filter the alphas"
        lead={<TabSwitch {...props} />}
        search={{ label: "Search alphas", placeholder: "Search name, description or tag", value: model.query, onChange: onQuery }}
        filters={{
          fields: [
            { id: "state", label: "Backtest", options: STATE_CHOICES, values: model.state ? [model.state] : [] },
            ...(tags.length > 0 ? [{ id: "tag", label: "Tag", multi: true, options: tags.map((tag) => ({ value: tag, label: tag })), values: model.tags }] : []),
          ],
          onChange: (field, values) => (field === "state" ? props.onFilter({ state: (values[0] as AlphaState | undefined) ?? null }) : props.onFilter({ tags: values })),
          onClear: props.onClearFilters,
        }}
        sort={{ value: sortChoiceOf(model.sort), options: SORT_CHOICES, onChange: (value) => SORT_CHOICES.find((choice) => choice.value === value) && props.onSortBy(SORT_CHOICES.find((choice) => choice.value === value)?.sort ?? model.sort) }}
        count={props.state.data ? (hasQuery(model) ? `${formatCount(props.matching)} of ${formatCount(props.total)}` : plural(props.total, "alpha")) : undefined}
        columns={{
          items: ALPHA_COLUMNS,
          visible: columns.visible,
          noRoom: columns.choice.noRoom,
          onToggle: (id) => columns.choice.toggle(id, ALPHA_COLUMNS.map((column) => column.id)),
          onReset: columns.choice.reset,
        }}
        view={[
          {
            id: "auto-eval",
            label: "Evaluate alphas automatically",
            hint: "Runs the alpha code an AI changed, as you, on this computer.",
            checked: autoEval,
            disabled: model.autoEval.busy || props.state.data === null,
            onChange: props.onAutoEval,
          },
        ]}
        selection={
          pooled > 0
            ? {
                count: pooled,
                note: notes.length > 0 ? notes.join(" ") : `Ticked for the pool, at most ${POOL_LIMIT}.`,
                actions: [{ id: "pool", label: "Open pool", icon: "layers", onPress: () => props.onTab("pool") }],
                onClear: props.onClearPool,
              }
            : undefined
        }
      />
      {model.autoEval.error ? <Text size="sm" tone="danger" announce>{`The setting did not change. ${model.autoEval.error}`}</Text> : null}
    </Stack>
  );
}

export function Changes({ fresh }: { fresh: Readonly<Record<string, AlphasMark>> }) {
  const marks = Object.values(fresh);
  const added = marks.filter((mark) => mark === "new").length;
  const updated = marks.filter((mark) => mark === "updated").length;
  const stopped = marks.filter((mark) => mark === "error").length;
  if (added + updated + stopped === 0) {
    return null;
  }
  const parts = [
    added > 0 ? `${plural(added, "alpha")} added` : null,
    updated > 0 ? `${plural(updated, "alpha")} with a new backtest` : null,
    stopped > 0 ? `${plural(stopped, "alpha")} stopped loading` : null,
  ].filter(Boolean);
  return (
    <Notice tone="info" title={`${parts.join(", ")} since you opened this list`} icon="refresh">
      Marked in the list below. The numbers are those of each alpha's latest backtest.
    </Notice>
  );
}

export const ALPHA_COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "name", label: "Alpha", locked: true },
  { id: "about", label: "Description" },
  { id: "params", label: "Parameters" },
  { id: "data", label: "Data" },
  { id: "total_return", label: "Return" },
  { id: "sharpe_ratio", label: "Sharpe" },
  { id: "max_drawdown", label: "MDD" },
  { id: "cost", label: "Fee rate / Turnover" },
  { id: "win_rate", label: "Win rate" },
  { id: "runs", label: "Runs" },
  { id: "modified", label: "Changed" },
];

/** Which of the columns are on show: the viewer's choice (kept in the browser), or the usual ones. */
function useAlphaColumns() {
  const choice = useColumnChoice("alphas");
  return { choice, visible: choice.wanted ?? ALPHA_COLUMNS.map((column) => column.id) };
}

type AlphaColumns = ReturnType<typeof useAlphaColumns>;

const lineOf = (row: LibraryRow) => (row.error ? null : row.metrics);
const dataOf = (row: LibraryRow) => (row.universe === null ? EMPTY : datasetsShort(row.universe));

function alphaColumns(props: AlphasViewProps, now: Date): DataColumn<LibraryRow>[] {
  const fresh = props.fresh ?? {};
  return [
    {
      id: "name",
      label: "Alpha",
      priority: 1,
      minWidth: 200,
      sortable: true,
      primary: true,
      title: (row) => row.name,
      render: (row, cell) => {
        const mark = fresh[row.name];
        return (
          <CellLine>
            <CellLink onPress={() => props.onOpen(row.name)} tab={cell.tab} label={`Open alpha ${row.name}`}>
              {row.name}
            </CellLink>
            {mark && mark !== "error" ? <StatusChip label={MARK_WORD[mark]} tone="info" icon={mark === "new" ? "sparkles" : "refresh"} /> : null}
            {row.error ? <StatusChip label={mark === "error" ? MARK_WORD.error : "Does not load"} tone="danger" reason={row.error} reasonTitle="Why it does not load" tab={cell.tab} /> : null}
            {!row.error && row.metrics === null ? <StatusChip label="No backtest" tone="muted" /> : null}
          </CellLine>
        );
      },
    },
    {
      id: "about",
      label: "Description",
      priority: 3,
      width: 220,
      title: (row) => row.error ?? (row.description === "" ? "No description" : row.description),
      render: (row) => <CellText tone={row.error ? "danger" : "muted"}>{row.error ?? (row.description === "" ? "No description" : row.description)}</CellText>,
    },
    { id: "params", label: "Parameters", priority: 3, width: 170, title: (row) => paramsLine(row.params), render: (row) => <CellText mono>{paramsLine(row.params)}</CellText> },
    { id: "data", label: "Data", priority: 3, width: 150, title: (row) => dataOf(row), render: (row) => <CellText mono>{dataOf(row)}</CellText> },
    ...listMetricColumns<LibraryRow>(lineOf, { sortable: ["total_return", "sharpe_ratio", "max_drawdown"] }),
    { id: "runs", label: "Runs", align: "end", priority: 2, width: 60, sortable: true, render: (row) => <CellText number>{formatCount(row.runs)}</CellText> },
    {
      id: "modified",
      label: "Changed",
      priority: 3,
      width: 96,
      sortable: true,
      title: (row) => row.modified ?? undefined,
      render: (row) => <CellText tone="muted">{row.modified ? formatAgo(row.modified, now) : EMPTY}</CellText>,
    },
  ];
}

function AlphasTable(
  props: AlphasViewProps & { columns: AlphaColumns; rows: LibraryRow[]; loading: boolean; banner: ReactNode; empty: ReactNode; body: ReturnType<typeof pageRows> | null; total: number },
) {
  const { rows, model, fresh = {}, body, columns } = props;
  const now = useNow();
  const inPool = (name: string) => model.pool.includes(name);
  return (
    <DataTable
      label="Alphas"
      columns={alphaColumns(props, now)}
      rows={rows}
      rowKey={(row) => row.name}
      menuOpenRow={props.menuOpen}
      choice={columns.choice}
      loading={props.loading}
      slow={props.state.slow}
      banner={props.banner}
      empty={props.empty}
      onOpen={(row) => props.onOpen(row.name)}
      openLabel={(row) => `Open alpha ${row.name}`}
      fresh={(row) => fresh[row.name] !== undefined}
      current={model.open}
      sort={{ key: model.sort.key, asc: model.sort.asc, onSort: props.onSortColumn }}
      selection={{
        selected: model.pool,
        onToggle: props.onTogglePool,
        rowLabel: (name) => `Tick alpha ${name} for the pool`,
        disabled: (name) => !inPool(name) && model.pool.length >= POOL_LIMIT,
        onClear: props.onClearPool,
      }}
      rowMenu={(row) => [
        {
          id: "verbs",
          items: [
            { id: "runs", label: "Show its runs", icon: "runs" },
            { id: "pool", label: inPool(row.name) ? "Remove from the pool" : "Add to the pool", icon: "layers", disabled: !inPool(row.name) && model.pool.length >= POOL_LIMIT },
          ],
        },
      ]}
      onRowAction={(row, action) => {
        if (action === "runs") {
          props.onAddress(`/research/runs?alpha=${encodeURIComponent(row.name)}`);
        } else if (action === "pool") {
          props.onTogglePool(row.name);
        }
      }}
      copyId={(row) => row.name}
      footer={
        body
          ? { page: body.page, pageSize: model.size, pageSizes: TABLE_PAGE_SIZES, total: body.matching, onPage: props.onPage, onPageSize: props.onPageSize }
          : undefined
      }
    />
  );
}
