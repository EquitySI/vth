import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { DatasetRow } from "../../design/contract/datasets";
import {
  Badge,
  Button,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  ListToolbar,
  Menu,
  Notice,
  Screen,
  Stack,
  StateDot,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
  type MenuGroup,
  type MenuItem,
  type StatusTone,
} from "../../design/primitives";
import { formatCount } from "../shared/format";
import { menuLabel, rowMenuOf, statusText, type RowAction } from "./entries";
import { canFollow, followTrouble, type Followed, type FollowItem } from "./follow";
import { formatBytes, formatMegabytes, formatRange, missingOf, venueFull, venueLabel } from "./format";
import {
  countsOf,
  emptyText,
  filtered,
  KINDS,
  NO_FILTERS,
  optionsOf,
  PAGE_SIZES,
  pageOf,
  shown,
  sortChoice,
  sortOf,
  STATES,
  symbolsText,
  tierOf,
  TIERS,
  type ListView,
  type SortColumn,
  type Sourced,
  type SourceTier,
} from "./list";
import type { DatasetsData, ListModel } from "./model";

// S-12: one list of every dataset file and every broker market at 1m and 1d, downloaded or not (D-122, D-131), in the list
// pattern: search, filters, Sort, Columns, the symbol lists, a row menu and a pager. Its filters, sort and page are the
// address's. The PC downloads (on the download form), updates, exports and deletes.

export interface DatasetsHandlers {
  onView: (change: Partial<ListView>, options?: { replace?: boolean }) => void;
  onRow: (action: RowAction, row: DatasetRow) => unknown;
  onOpen: (row: DatasetRow) => void;
  /** Open the symbol list of a broker's market. */
  onList: (market: string) => void;
  onDownloadNew: () => void;
  onImport: () => void;
  onSample: () => unknown;
  onRetry: () => void;
  onDismiss: () => void;
}

export interface DatasetsViewProps extends DatasetsHandlers {
  state: ScreenState<DatasetsData>;
  /** The follow list was read, so a row can offer its Follow switch. */
  follows: boolean;
  model: ListModel;
  view: ListView;
  /** What is working: "<action> <id>" of a row whose action is on its way. */
  busy: readonly string[];
  /** The Storage panel (`?panel=storage`), drawn above the table while it is open. */
  storage?: ReactNode;
  /** The dataset plugins to install in place, under the list. */
  plugins?: ReactNode;
  /** The dialog that sits over the list. */
  children?: ReactNode;
}

export const TIER_WORD: Record<SourceTier, string> = { official: "Official", community: "Community" };
export const KIND_WORD: Record<string, string> = { market: "Market", venue: "Venue", panel: "Panel", import: "Import", sample: "Sample" };
const KIND_FILTER_WORDS: Record<string, string> = { market: "Broker market", venue: "One venue", panel: "Panel", import: "Import", sample: "Sample" };
const STATE_WORDS: Record<string, string> = { downloaded: "Downloaded", not_downloaded: "Not downloaded", downloading: "Downloading", failed: "Failed" };
const STATE_TONE: Record<DatasetRow["state"], StatusTone> = { downloading: "info", failed: "danger", downloaded: "success", not_downloaded: "muted" };
const STATE_ICON = { downloading: "download", failed: "alert", downloaded: "check", not_downloaded: "circle" } as const;

/** The columns the Columns menu offers; the name cannot be hidden. */
export const DATASET_COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "dataset", label: "Dataset", locked: true },
  { id: "source", label: "Source" },
  { id: "kind", label: "Kind" },
  { id: "venue", label: "Venue" },
  { id: "bar", label: "Bar" },
  { id: "symbols", label: "Symbols" },
  { id: "end", label: "Range" },
  { id: "size", label: "Size" },
  { id: "memory", label: "Memory" },
  { id: "state", label: "State" },
];

const dash = (text: string | null) => text ?? "-";
const notListed = (row: DatasetRow) => row.kind === "market" && row.listed.length === 0 && row.file === null;

/** Where a dataset comes from: Official, or Community with the plugin's owner that installed it. A sample is generated. */
function Source({ row, tab }: { row: DatasetRow & Sourced; tab: 0 | -1 }) {
  if (row.kind === "sample") {
    return <CellText tone="muted">Generated</CellText>;
  }
  if (tierOf(row) === "official") {
    return <Badge label="Official" tone="info" quiet />;
  }
  return (
    <CellLine>
      <Badge label="Community" tone="default" icon="user" />
      {row.owner ? (
        <StatusChip label={row.owner} tone="muted" icon="info" reason={row.plugin ? `Installed from the plugin ${row.plugin}.` : "Installed from a plugin."} reasonTitle="Where this dataset comes from" tab={tab} />
      ) : null}
    </CellLine>
  );
}

/** A followed dataset: Following while its feed runs, else why no bars arrive. */
function FollowMark({ item, tab }: { item: FollowItem; tab: 0 | -1 }) {
  const trouble = followTrouble(item);
  return trouble === null ? (
    <Badge label="Following" tone="success" dot quiet />
  ) : (
    <StatusChip label="Not updating" tone="warning" icon="alert" reason={trouble} reasonTitle="Why this followed dataset gets no new bars" tab={tab} />
  );
}

function columnsOf(props: DatasetsViewProps): DataColumn<DatasetRow & Sourced & Followed>[] {
  const fresh = props.model.fresh;
  return [
    {
      id: "dataset",
      label: "Dataset",
      priority: 1,
      minWidth: 200,
      sortable: true,
      primary: true,
      title: (row) => `${row.id}, ${KIND_FILTER_WORDS[row.kind] ?? row.kind}`,
      render: (row, cell) => (
        <CellLine>
          <CellLink mono keep tab={cell.tab} label={`Open ${row.id}`} onPress={() => props.onOpen(row)}>
            {row.id}
          </CellLink>
          {row.follow ? <FollowMark item={row.follow} tab={cell.tab} /> : row.live ? <Badge label="Live" tone="success" dot quiet /> : null}
          {fresh.includes(row.id) ? <StatusChip label="New" tone="info" icon="sparkles" /> : null}
        </CellLine>
      ),
    },
    {
      id: "source",
      label: "Source",
      priority: 2,
      width: 132,
      title: (row) => (row.kind === "sample" ? "Generated" : TIER_WORD[tierOf(row)]),
      render: (row, cell) => <Source row={row} tab={cell.tab} />,
    },
    { id: "kind", label: "Kind", priority: 3, width: 72, title: (row) => KIND_FILTER_WORDS[row.kind], render: (row) => <CellText tone="muted">{KIND_WORD[row.kind] ?? row.kind}</CellText> },
    {
      id: "venue",
      label: "Venue",
      priority: 3,
      width: 150,
      title: (row) => venueFull(row),
      render: (row) => (
        <span title={venueFull(row)}>
          <CellText tone={venueLabel(row) === "Unknown venue" ? "muted" : undefined}>{venueLabel(row)}</CellText>
        </span>
      ),
    },
    { id: "bar", label: "Bar", priority: 1, width: 56, sortable: true, render: (row) => <CellText number>{row.interval}</CellText> },
    {
      id: "symbols",
      label: "Symbols",
      priority: 2,
      width: 136,
      sortable: true,
      title: (row) => (notListed(row) ? "List not made yet: it is made at the first download" : symbolsText(row)),
      render: (row) => {
        if (notListed(row)) {
          return <CellText tone="muted">No list yet</CellText>;
        }
        const missing = row.kind === "market" && row.file !== null ? missingOf(row).length : 0;
        return (
          <CellLine>
            <CellText number>{symbolsText(row)}</CellText>
            {missing > 0 ? <CellText tone="warning">{`${missing} missing`}</CellText> : null}
          </CellLine>
        );
      },
    },
    { id: "end", label: "Range", priority: 3, width: 196, sortable: true, title: (row) => formatRange(row.start, row.end), render: (row) => <CellText number>{formatRange(row.start, row.end)}</CellText> },
    {
      id: "size",
      label: "Size",
      align: "end",
      priority: 2,
      width: 84,
      sortable: true,
      render: (row) => <CellText number tone="muted">{dash(row.size_bytes === null ? null : formatBytes(row.size_bytes))}</CellText>,
    },
    {
      id: "memory",
      label: "Memory",
      align: "end",
      priority: 3,
      width: 96,
      sortable: true,
      render: (row) =>
        row.memory_bytes === null ? (
          <CellText number tone="muted">
            -
          </CellText>
        ) : (
          <CellLine>
            <CellText number>{formatMegabytes(row.memory_bytes)}</CellText>
            {row.cached ? <StateDot label="In the data cache" /> : null}
          </CellLine>
        ),
    },
    {
      id: "state",
      label: "State",
      priority: 1,
      width: 156,
      sortable: true,
      render: (row, cell) => (
        <StatusChip
          label={statusText(row)}
          tone={STATE_TONE[row.state]}
          icon={STATE_ICON[row.state]}
          {...(row.state === "failed" && row.error ? { reason: row.error, reasonTitle: "Why the download failed" } : {})}
          tab={cell.tab}
        />
      ),
    },
  ];
}

const ICON_OF: Record<RowAction, MenuItem["icon"]> = {
  cancel: "stop",
  download: "download",
  open: "arrowRight",
  refresh: "refresh",
  symbols: "tag",
  plugin: "puzzle",
  follow: "clock",
  export: "upload",
  delete: "trash",
};

function menuOf(row: DatasetRow & Sourced & Followed, busy: readonly string[], follows: boolean): MenuGroup[] {
  const verbs = rowMenuOf(row);
  // The switch sits after what brings the data up to date, before Export and Delete.
  const ends = (action: RowAction) => action === "export" || action === "delete";
  const actions: RowAction[] = follows && canFollow(row) ? [...verbs.filter((action) => !ends(action)), "follow", ...verbs.filter(ends)] : verbs;
  const items = actions.map((action) => ({
    id: action,
    label: menuLabel(row, action),
    icon: ICON_OF[action],
    ...(action === "delete" ? { danger: true } : {}),
    ...(action === "follow" ? { checked: row.follow !== undefined } : {}),
    ...(busy.includes(`${action} ${row.id}`) ? { busy: true, disabled: true } : {}),
  }));
  return items.length > 0 ? [{ id: "verbs", items }] : [];
}

/** The symbol lists of the broker markets the rows name, each once, with how many symbols it holds. */
function listsOf(items: readonly DatasetRow[]): MenuItem[] {
  const lists = new Map<string, MenuItem>();
  for (const row of items) {
    if (row.kind === "market" && row.market_id && !lists.has(row.market_id)) {
      const held = items.filter((other) => other.market_id === row.market_id).reduce((most, other) => Math.max(most, other.listed.length), 0);
      lists.set(row.market_id, { id: row.market_id, label: row.market_id, detail: held > 0 ? `${formatCount(held)} symbols` : "Made at the first download" });
    }
  }
  return [...lists.values()];
}

function Toolbar({ items, count, props, columns }: { items: DatasetRow[]; count: number; props: DatasetsViewProps; columns: ReturnType<typeof useColumnChoice> }) {
  const { view, onView } = props;
  const { venues, intervals } = optionsOf(items);
  const tiers = (tier: SourceTier) => items.filter((row) => row.kind !== "sample" && tierOf(row) === tier).length;
  const storage = view.panel === "storage";
  const sort = sortChoice(view);
  const lists = listsOf(items);
  const fields: Record<string, keyof ListView> = { state: "state", venue: "venue", interval: "interval", kind: "kind", source: "source" };
  return (
    <ListToolbar
      label="Search and filter the datasets"
      search={{ label: "Search datasets", placeholder: "Search name, venue or symbol", value: view.q, onChange: (q) => onView({ q, page: 1 }, { replace: true }) }}
      filters={{
        fields: [
          { id: "state", label: "State", multi: true, options: STATES.map((value) => ({ value, label: STATE_WORDS[value] ?? value })), values: view.state },
          { id: "kind", label: "Kind", multi: true, options: KINDS.filter((kind) => items.some((row) => row.kind === kind)).map((value) => ({ value, label: KIND_FILTER_WORDS[value] ?? value })), values: view.kind },
          { id: "interval", label: "Bar", multi: true, options: intervals.map((value) => ({ value, label: value })), values: view.interval },
          { id: "venue", label: "Venue", multi: true, options: venues.map((value) => ({ value, label: value })), values: view.venue },
          { id: "source", label: "Source", multi: true, options: TIERS.map((tier) => ({ value: tier, label: `${TIER_WORD[tier]} (${tiers(tier)})` })), values: view.source },
        ],
        onChange: (field, values) => {
          const name = fields[field];
          if (name) {
            onView({ [name]: values, page: 1 });
          }
        },
        onClear: () => onView(NO_FILTERS),
      }}
      sort={{ value: sort.value, options: sort.options, onChange: (value) => onView({ ...sortOf(value), page: 1 }) }}
      count={filtered(view) ? `${formatCount(count)} of ${formatCount(items.length)}` : `${formatCount(items.length)} datasets`}
      columns={{
        items: DATASET_COLUMNS,
        visible: columns.wanted ?? DATASET_COLUMNS.map((column) => column.id),
        noRoom: columns.noRoom,
        onToggle: (id) => columns.toggle(id, DATASET_COLUMNS.map((column) => column.id)),
        onReset: columns.reset,
      }}
      end={
        <>
          <Button size="sm" variant="ghost" icon="database" label="Storage" pressed={storage} onPress={() => onView({ panel: storage ? "" : "storage" })} />
          {lists.length > 0 ? <Menu label="Symbol lists" icon="tag" look="ghost" align="end" groups={[{ id: "lists", items: lists }]} onPick={props.onList} /> : null}
        </>
      }
    />
  );
}

/** The line under the title: what is downloaded of the datasets (the sample apart), the size on disk, and where they come from. */
export function countsLine(items: readonly DatasetRow[]): string {
  const real = items.filter((row) => row.kind !== "sample");
  const counts = countsOf(items);
  const held = real.filter((row) => row.file !== null).length;
  const tiers = (tier: SourceTier) => real.filter((row) => tierOf(row) === tier).length;
  return `${formatCount(held)} of ${formatCount(real.length)} downloaded, ${formatBytes(counts.bytes)} on disk · ${formatCount(tiers("official"))} Official, ${formatCount(tiers("community"))} Community`;
}

export function DatasetsView(props: DatasetsViewProps) {
  const { state, model, view } = props;
  const columns = useColumnChoice("datasets");
  const items = state.data?.items ?? [];
  const rows = shown(items, view);
  const page = pageOf(rows, view);
  const failed = items.filter((row) => row.state === "failed" && row.error);
  const loading = state.status === "loading";

  if (state.status === "error" && !state.data) {
    return (
      <Screen title="Datasets">
        <Notice tone="danger" title="The datasets did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The server did not answer."}
        </Notice>
      </Screen>
    );
  }

  const nothing =
    items.length === 0 ? (
      <EmptyState title="No datasets" action={{ label: "Download new data", onPress: props.onDownloadNew }}>
        Download data or run `vth data sample`.
      </EmptyState>
    ) : (
      <EmptyState title={emptyText(view)} {...(filtered(view) ? { action: { label: "Show every dataset", onPress: () => props.onView(NO_FILTERS), variant: "secondary" as const } } : {})}>
        <Text tone="muted">Change the search or a filter, or clear them to see every dataset.</Text>
      </EmptyState>
    );

  return (
    <Screen
      title="Datasets"
      subtitle={loading ? "Loading datasets" : countsLine(items)}
      aside={
        <Stack direction="row" gap={2} align="center" wrap>
          <Button variant="secondary" icon="flask" label="Sample data" onPress={props.onSample} />
          <Button variant="secondary" icon="upload" label="Import a file" popup="dialog" onPress={props.onImport} />
          <Button variant="primary" icon="download" label="Download new data" onPress={props.onDownloadNew} />
        </Stack>
      }
    >
      <Stack gap={3}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="The list could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
            {`${state.error.message} The list below is from the last time it loaded.`}
          </Notice>
        ) : null}
        {model.announcement ? (
          <Notice tone={model.announcement.tone} title={model.announcement.text} secondaryAction={{ label: "Dismiss", onPress: props.onDismiss }} />
        ) : null}
        {failed.length > 0 && model.announcement === null
          ? failed.map((row) => (
              <Notice key={row.id} tone="danger" title={`${row.id}: the download failed`}>
                {row.error}
              </Notice>
            ))
          : null}
        {view.panel === "storage" ? props.storage : null}
        <Stack gap={2}>
          <Toolbar items={items} count={rows.length} props={props} columns={columns} />
          <DataTable
            label="Datasets"
            columns={columnsOf(props)}
            rows={page.rows}
            rowKey={(row) => row.id}
            choice={columns}
            loading={loading}
            slow={state.slow}
            empty={nothing}
            onOpen={props.onOpen}
            openLabel={(row) => `Open ${row.id}`}
            fresh={(row) => model.fresh.includes(row.id)}
            busyRow={(row) => props.busy.some((key) => key.endsWith(` ${row.id}`))}
            sort={{
              key: view.sort === "" ? null : view.sort,
              asc: view.dir !== "desc",
              onSort: (key) => props.onView(view.sort === key ? { dir: view.dir === "desc" ? "asc" : "desc", page: 1 } : { sort: key as SortColumn, dir: "asc", page: 1 }),
            }}
            rowMenu={(row) => menuOf(row, props.busy, props.follows)}
            onRowAction={(row, action) => props.onRow(action as RowAction, row)}
            copyId={(row) => row.id}
            footer={
              rows.length > 0
                ? { page: page.page, pageSize: view.size, pageSizes: PAGE_SIZES, total: rows.length, onPage: (to) => props.onView({ page: to }), onPageSize: (size) => props.onView({ size, page: 1 }), noun: "datasets" }
                : undefined
            }
          />
        </Stack>
        {props.plugins}
        {props.children}
      </Stack>
    </Screen>
  );
}
