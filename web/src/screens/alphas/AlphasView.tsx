import type { ReactNode } from "react";
import type { LibraryRow, LibraryView } from "../../design/contract/alphas";
import type { ScreenState } from "../../design/contract/common";
import {
  Badge,
  Button,
  EmptyState,
  ListDetail,
  Notice,
  PaneProvider,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  TextField,
  Toolbar,
  useDevice,
  type Column,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount, plural } from "../shared/format";
import {
  MARK_WORD,
  POOL_LIMIT,
  counts,
  hasQuery,
  loadErrors,
  pageSizeOf,
  visibleRows,
  type AlphasMark,
  type AlphasModel,
  type AlphasSort,
  type AlphasTab,
} from "./alphasModel";
import { metricColumns } from "../runs/metricColumns";
import { AppAlphas } from "./AppAlphas";
import { paramsLine } from "./format";
import { ErrorText } from "./parts";
import { datasetsShort } from "../universe-shared/resolve";

// S-04: the Alpha library (Spec 16 section 18.4). A pure view of its state: the PC adds the Library | Pool
// tabs, the ticks for the pool, the auto-eval switch and New alpha; a tablet shows the alpha it opened beside
// the list; a phone opens an alpha as its own screen. The alpha's own screen is passed in as `detail`. The phone
// and tablet draw their list in AppAlphas.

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
  onQuery: (value: string) => void;
  onSortColumn: (key: string) => void;
  onSortBy: (sort: AlphasSort) => void;
  onMore: () => void;
  onTogglePool: (name: string) => void;
  onClearPool: () => void;
  onTab: (tab: AlphasTab) => void;
  onOpen: (name: string) => void;
  onAutoEval: (enabled: boolean) => void;
  onRetry: () => void;
  /** Go to an address of this app: Alpha Studio, New alpha. */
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
          ? `${summary(data.items, model)}. Updated ${formatAgo(state.fetched_at, now)}.`
          : undefined
      : "The correlation of the alphas ticked in the Library";
  const aside = (
    <>
      {refreshing ? <Spinner label="Updating the alphas" /> : null}
      <Button label="New alpha" icon="plus" variant="secondary" onPress={() => props.onAddress("/research/alphas/new")} />
    </>
  );

  const library = <LibraryPanel {...props} />;
  return (
    <Screen title="Alphas" {...(subtitle ? { subtitle } : {})} aside={aside}>
      <Tabs
        label="Alphas"
        tabs={[
          { id: "library", label: "Library", ...(data ? { count: data.items.length } : {}) },
          { id: "pool", label: "Pool", ...(model.pool.length > 0 ? { count: model.pool.length } : {}) },
        ]}
        active={model.tab}
        onSelect={(id) => props.onTab(id === "pool" ? "pool" : "library")}
      >
        {model.tab === "pool" ? (props.pool ?? null) : library}
      </Tabs>
      {props.detail}
    </Screen>
  );
}

/** "7 alphas, 6 with a backtest": what the library holds, or how much of it a search leaves. */
export function summary(items: readonly LibraryRow[], model: AlphasModel): string {
  const { alphas, withRuns } = counts(items);
  const found = hasQuery(model) ? `${plural(visibleRows(items, model).matching, "alpha")} match, of ${formatCount(alphas)}` : plural(alphas, "alpha");
  return `${found}, ${formatCount(withRuns)} with a backtest`;
}

function LibraryPanel(props: AlphasViewProps) {
  const { state, onRetry } = props;
  const loaded = state.data;
  if (state.status === "loading") {
    return (
      <Stack gap={3}>
        <Skeleton label="Loading the search" shape="rows" rows={1} />
        <Skeleton label="Loading the alphas" shape="table" rows={8} slow={state.slow} />
      </Stack>
    );
  }
  if ((state.status === "error" && !loaded) || !loaded) {
    return (
      <Notice tone="danger" title="The alphas did not load" action={{ label: "Try again", onPress: onRetry }}>
        <ErrorText error={state.error} />
      </Notice>
    );
  }
  if (state.status === "empty") {
    // The switch stays on an empty library: the first alpha a chat writes is the one it evaluates.
    return (
      <Stack gap={3}>
        <AutoEval {...props} enabled={loaded.auto_eval} />
        <EmptyState icon="flask" title="No alphas" action={{ label: "New alpha", onPress: () => props.onAddress("/research/alphas/new") }}>
          <Text tone="muted">Create one with New alpha. It appears here with its results once it has a backtest.</Text>
        </EmptyState>
      </Stack>
    );
  }
  return <LibraryBody {...props} view={loaded} stale={state.stale ? state.error : null} fetchedAt={state.fetched_at} />;
}

function LibraryBody(props: AlphasViewProps & { view: LibraryView; stale: ScreenState<LibraryView>["error"]; fetchedAt: string | null }) {
  const { view, model, stale, fetchedAt } = props;
  const now = useNow();
  const rows = visibleRows(view.items, model, pageSizeOf("pc"));
  return (
    <Stack gap={3}>
      {stale ? (
        <Notice tone="warning" title="The alphas could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {`${stale.message} Showing the list from ${formatAgo(fetchedAt, now)}.`}
        </Notice>
      ) : null}
      <Broken rows={loadErrors(view.items)} />
      <Filters {...props} items={view.items} autoEval={view.auto_eval} />
      <Changes fresh={props.fresh ?? {}} />
      {rows.rows.length === 0 ? (
        <EmptyState
          icon="search"
          title="No alphas match this search"
          action={{ label: "Clear search", onPress: () => props.onQuery(""), variant: "secondary" }}
        >
          <Text tone="muted">Search by a part of a name, a description or a tag.</Text>
        </EmptyState>
      ) : (
        <>
          <AlphasTable {...props} rows={rows.rows} />
          <Pager {...props} shown={rows.rows.length} matching={rows.matching} total={rows.total} pageSize={pageSizeOf("pc")} />
        </>
      )}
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

function AutoEval(props: AlphasViewProps & { enabled: boolean }) {
  const { autoEval } = props.model;
  return (
    <Stack gap={1}>
      <Switch
        label="Evaluate alphas automatically"
        hint="Evaluating runs the alpha code an AI changed, as you, on this computer."
        checked={props.enabled}
        disabled={autoEval.busy}
        onChange={props.onAutoEval}
      />
      {autoEval.error ? (
        <Text size="sm" tone="danger" announce>{`The setting did not change. ${autoEval.error}`}</Text>
      ) : null}
    </Stack>
  );
}

/** One line: the search, what is ticked for the pool, and the auto-evaluation switch at the far end. */
function Filters(props: AlphasViewProps & { items: readonly LibraryRow[]; autoEval: boolean }) {
  const { model, onQuery } = props;
  return (
    <Stack gap={2}>
      <Toolbar
        label="Search and pool"
        start={
          <Stack direction="row" gap={2} align="center" wrap>
            <TextField label="Search alphas" compact icon="search" placeholder="Name, description or tag" value={model.query} onChange={onQuery} />
            {model.pool.length > 0 ? <PoolBar {...props} /> : null}
          </Stack>
        }
        end={<AutoEval {...props} enabled={props.autoEval} />}
      />
      <PoolWarnings {...props} />
    </Stack>
  );
}

function PoolBar(props: AlphasViewProps) {
  const count = props.model.pool.length;
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text size="sm" weight="medium" variant="number">{`${count} of ${POOL_LIMIT} ticked for the pool`}</Text>
      <Button label="Open pool" icon="layers" size="sm" onPress={() => props.onTab("pool")} context={`of ${count} alphas`} />
      <Button label="Clear ticks" size="sm" variant="ghost" onPress={props.onClearPool} />
    </Stack>
  );
}

/** What the ticks cannot do yet, on a line of its own so the toolbar keeps its height. */
function PoolWarnings({ model, items }: AlphasViewProps & { items: readonly LibraryRow[] }) {
  const count = model.pool.length;
  if (count === 0) {
    return null;
  }
  const without = model.pool.filter((name) => items.some((row) => row.name === name && row.metrics === null)).length;
  const lines = [
    count < 2 ? "Tick a second alpha to compare their returns." : null,
    count >= POOL_LIMIT ? "That is the most a pool takes. Untick an alpha to add another." : null,
    without > 0 ? `${plural(without, "ticked alpha")} ${without === 1 ? "has" : "have"} no backtest and ${without === 1 ? "is" : "are"} left out.` : null,
  ].filter((line) => line !== null);
  return lines.length === 0 ? null : <Text size="sm" tone="warning">{lines.join(" ")}</Text>;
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

function NameCell({ row, mark }: { row: LibraryRow; mark: AlphasMark | undefined }) {
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text weight="medium">{row.name}</Text>
        {mark && mark !== "error" ? <Badge label={MARK_WORD[mark]} tone="info" /> : null}
        {row.error ? <Badge label={mark === "error" ? MARK_WORD.error : "Does not load"} tone="danger" icon="alert" /> : null}
        {!row.error && row.metrics === null ? <Badge label="No backtest" quiet /> : null}
      </Stack>
    </Stack>
  );
}

/** What the alpha is, or why it does not load. */
function About({ row }: { row: LibraryRow }) {
  const text = row.error ?? (row.description === "" ? "No description" : row.description);
  return (
    <Text size="sm" tone={row.error ? "danger" : "muted"} weight="regular" truncate>
      {text}
    </Text>
  );
}

function AlphasTable(props: AlphasViewProps & { rows: LibraryRow[] }) {
  const { rows, model, fresh = {} } = props;
  const now = useNow();
  const lineOf = (row: LibraryRow) => (row.error ? null : row.metrics);
  // The five numbers a result is judged by, in the order every screen gives them.
  const columns: Column<LibraryRow>[] = [
    { key: "name", header: "Alpha", primary: true, keep: true, sortable: true, cell: (row) => <NameCell row={row} mark={fresh[row.name]} /> },
    { key: "about", header: "Description", hideBelow: "wide", cell: (row) => <About row={row} /> },
    { key: "params", header: "Parameters", hideBelow: "full", cell: (row) => <Text variant="mono" size="sm" truncate>{paramsLine(row.params)}</Text> },
    { key: "data", header: "Data", hideBelow: "wide", cell: (row) => <Text variant="mono" size="sm" nowrap>{row.universe === null ? EMPTY : datasetsShort(row.universe)}</Text> },
    ...metricColumns<LibraryRow>(lineOf, { sortable: ["total_return", "sharpe_ratio", "max_drawdown"] }),
    { key: "runs", header: "Runs", align: "end", sortable: true, cell: (row) => <Text variant="number">{formatCount(row.runs)}</Text> },
    { key: "modified", header: "Changed", sortable: true, hideBelow: "wide", cell: (row) => <Text size="sm" tone="muted" nowrap>{row.modified ? formatAgo(row.modified, now) : EMPTY}</Text> },
  ];
  return (
    <Table
      label="Alphas"
      columns={columns}
      rows={rows}
      rowKey={(row) => row.name}
      dense
      onOpen={(row) => props.onOpen(row.name)}
      openLabel={(row) => `Open alpha ${row.name}`}
      highlight={(row) => fresh[row.name] !== undefined}
      sort={{ key: model.sort.key, asc: model.sort.asc, onSort: props.onSortColumn }}
      selection={{
        selected: model.pool,
        onToggle: props.onTogglePool,
        rowLabel: (row) => `Tick alpha ${row.name} for the pool`,
        limit: POOL_LIMIT,
      }}
    />
  );
}

function Pager(props: AlphasViewProps & { shown: number; matching: number; total: number; pageSize: number }) {
  const { shown, matching, total, pageSize } = props;
  const remaining = matching - shown;
  if (remaining > 0) {
    return (
      <Stack gap={2}>
        <Text size="sm" tone="muted" align="center" announce>{`Showing ${formatCount(shown)} of ${formatCount(matching)} alphas`}</Text>
        <Button label={`Show ${formatCount(Math.min(pageSize, remaining))} more`} variant="secondary" fill onPress={props.onMore} />
      </Stack>
    );
  }
  return hasQuery(props.model) ? (
    <Text size="sm" tone="muted" align="center" announce>{`${formatCount(matching)} of ${formatCount(total)} alphas match`}</Text>
  ) : null;
}
