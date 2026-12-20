import type { ScreenState } from "../../design/contract/common";
import type { StrategyRow } from "../../design/contract/strategies";
import { useT, type Translate } from "../../i18n";
import {
  Button,
  CellLine,
  CellLink,
  CellText,
  DataTable,
  EmptyState,
  ListToolbar,
  Notice,
  Screen,
  Spinner,
  Stack,
  StatusChip,
  Text,
  useColumnChoice,
  type DataColumn,
} from "../../design/primitives";
import { periodSentence } from "../../design/primitives/period";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, formatCount, plural } from "../shared/format";
import { listMetricColumns } from "../alphas/listColumns";
import type { ListedView } from "../strategy-shared/client";
import { versionLine } from "../strategy-shared/words";
import { FLAG_CHOICES, PAGE_SIZES, SORT_CHOICES, rowsInPeriod, shownRows, warningsText, type ListPlace, type PeriodRow, type RowMark, type StrategyFlag, type StrategySort } from "./model";

// S-39: every strategy with its latest fit inside the period, how it did out of sample and where its versions run (Spec 16
// section 18.36), as a dense table with Filter, Columns, a row menu and a footer. A pure view; it is PC only.

export interface StrategiesViewProps {
  state: ScreenState<ListedView>;
  place: ListPlace;
  /** Rows a refresh added or changed. */
  fresh?: Readonly<Record<string, RowMark>> | undefined;
  /** The gallery draws the menu of this strategy's row open. */
  menuOpen?: string | undefined;
  onSearch: (q: string) => void;
  onSort: (sort: StrategySort) => void;
  onFlag: (flag: StrategyFlag | null) => void;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
  onRetry: () => void;
  /** Widen the period to the next range, from a list in which no strategy has a fit. */
  onWiden?: (() => void) | undefined;
  onNavigate: (address: string) => void;
}

export const STRATEGY_COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "name", label: "Strategy", locked: true },
  { id: "version", label: "Latest fit" },
  { id: "warnings", label: "Warnings" },
  { id: "total_return", label: "Return" },
  { id: "sharpe_ratio", label: "Sharpe" },
  { id: "max_drawdown", label: "MDD" },
  { id: "cost", label: "Fee rate / Turnover" },
  { id: "win_rate", label: "Win rate" },
  { id: "runs", label: "Runs on" },
];

/** The ids of the columns a click on a header sorts by: the list's own sorts, in the words of its menu. */
const SORT_OF: Record<string, StrategySort> = { name: "name", total_return: "return", sharpe_ratio: "sharpe", max_drawdown: "drawdown" };

const NO_FIT = "No fit in this period";

/** Where the versions of a strategy run, in one short line; the whole list is in the title. */
export function runsOnText(row: StrategyRow): string {
  const accounts = row.accounts.length;
  const paper = row.paper.length;
  if (accounts + paper === 0) {
    return "No account, no paper session";
  }
  return [accounts > 0 ? plural(accounts, "account") : null, paper > 0 ? plural(paper, "paper session") : null].filter(Boolean).join(", ");
}

function runsOnTitle(row: StrategyRow, t: Translate): string {
  return [
    ...row.accounts.map((account) => t(account.environment === "LIVE" ? "{}, Live, @{n}" : "{}, Sandbox, @{n}", account.account, String(account.version))),
    ...row.paper.map((session) => t("Paper session {}, @{n}", session.session, String(session.version))),
  ].join("; ");
}

export function StrategiesView(props: StrategiesViewProps) {
  const { state, place, onRetry, onNavigate } = props;
  const now = useNow();
  const data = state.data;
  const t = useT();
  const columns = useColumnChoice("strategies");
  const visible = columns.wanted ?? STRATEGY_COLUMNS.map((column) => column.id);
  const create = () => onNavigate("/research/strategies/new");
  const loading = state.status === "loading";
  const failed = !loading && !data;
  const items = data?.items ?? [];
  const empty = data !== null && items.length === 0;
  const inside = rowsInPeriod(items);
  const noFit = inside.length > 0 && inside.every((row) => row.fit === null);
  const rows = noFit ? [] : shownRows(inside, place);
  const pages = Math.max(1, Math.ceil(rows.length / place.size));
  const page = Math.min(place.page, pages);
  const shown = rows.slice((page - 1) * place.size, page * place.size);
  const filtered = place.q.trim() !== "" || place.flag !== null;
  const counted = filtered ? `${formatCount(rows.length)} of ${plural(items.length, "strategy", "strategies")}` : plural(items.length, "strategy", "strategies");
  const marks = Object.entries(props.fresh ?? {});

  const subtitle = loading ? "Loading the strategies" : data && !empty ? `${counted}. Updated ${formatAgo(state.fetched_at, now)}.` : undefined;
  const banner = failed ? (
    <Notice tone="danger" title="The strategies did not load" action={{ label: "Try again", onPress: onRetry }}>
      {state.error?.message ?? "The server did not answer."}
    </Notice>
  ) : state.stale && state.error ? (
    <Notice tone="warning" title="The list could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
      {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
    </Notice>
  ) : null;
  const nothing = noFit && props.onWiden ? (
    <EmptyState
      icon="clock"
      title={`No fits in the ${periodSentence(place.period)}`}
      action={{ label: "Widen the period", onPress: props.onWiden, variant: "secondary" }}
    >
      <Text tone="muted">Strategies are filtered by when a fit was saved. Widen the period to see more.</Text>
    </EmptyState>
  ) : empty ? (
    <EmptyState icon="merge" title="No strategies yet" action={{ label: "New strategy", onPress: create }}>
      <Text tone="muted">Combine alphas into one with New strategy.</Text>
    </EmptyState>
  ) : failed ? (
    <Text tone="muted">Nothing was read yet.</Text>
  ) : (
    <EmptyState icon="search" title="No strategy matches" action={{ label: "Clear filters", onPress: () => { props.onSearch(""); props.onFlag(null); }, variant: "secondary" }}>
      <Text tone="muted">{`Nothing has "${place.q.trim()}" in its name, dataset, profile or method.`}</Text>
    </EmptyState>
  );

  const fresh = props.fresh ?? {};
  const tableColumns: DataColumn<PeriodRow>[] = [
    {
      id: "name",
      label: "Strategy",
      priority: 1,
      minWidth: 200,
      sortable: true,
      primary: true,
      title: (row) => row.name,
      render: (row, cell) => (
        <CellLine>
          <CellLink tab={cell.tab} label={`${row.name} open the strategy`} onPress={() => onNavigate(`/research/strategies/${encodeURIComponent(row.name)}`)}>
            {row.name}
          </CellLink>
          {fresh[row.name] ? <StatusChip label={fresh[row.name] === "new" ? "New" : "New version"} tone="info" icon="sparkles" /> : null}
          {row.newest.due ? <StatusChip label="Refit due" tone="warning" icon="clock" /> : null}
        </CellLine>
      ),
    },
    {
      id: "version",
      label: "Latest fit",
      priority: 3,
      width: 300,
      title: (row) => (row.fit ? versionLine(row.fit) : NO_FIT),
      render: (row) => <CellText tone="muted">{row.fit ? versionLine(row.fit) : NO_FIT}</CellText>,
    },
    {
      id: "warnings",
      label: "Warnings",
      priority: 2,
      width: 110,
      render: (row) =>
        !row.fit ? <CellText tone="muted">{EMPTY}</CellText> : row.fit.warnings > 0 ? <StatusChip label={warningsText(row.fit.warnings)} tone="warning" icon="alert" /> : <CellText tone="muted">{warningsText(0)}</CellText>,
    },
    ...listMetricColumns<PeriodRow>((row) => (row.fit ? { ...row.fit.metrics } : null), { sortable: ["total_return", "sharpe_ratio", "max_drawdown"] }),
    { id: "runs", label: "Runs on", priority: 3, width: 190, title: (row) => runsOnTitle(row, t), render: (row) => <CellText tone="muted">{runsOnText(row)}</CellText> },
  ];

  const aside = (
    <>
      {state.stale && !state.error ? <Spinner label="Updating the strategies" /> : null}
      <Button label="New strategy" icon="plus" onPress={create} />
    </>
  );
  if (empty) {
    return (
      <Screen title="Strategies" aside={aside}>
        {nothing}
      </Screen>
    );
  }

  return (
    <Screen title="Strategies" {...(subtitle ? { subtitle } : {})} aside={aside}>
      <Stack gap={2}>
        <ListToolbar
          label="Search and filter the strategies"
          search={{ label: "Search strategies", placeholder: "Search name, dataset, profile or method", value: place.q, onChange: props.onSearch }}
          filters={{
            fields: [{ id: "flag", label: "Show", options: FLAG_CHOICES, values: place.flag ? [place.flag] : [] }],
            onChange: (_field, values) => props.onFlag((values[0] as StrategyFlag | undefined) ?? null),
            onClear: () => props.onFlag(null),
          }}
          sort={{ value: place.sort, options: SORT_CHOICES.map((choice) => ({ value: choice.value, label: choice.label })), onChange: (value) => props.onSort(value as StrategySort) }}
          count={data && !empty ? (filtered ? `${formatCount(rows.length)} of ${formatCount(items.length)}` : plural(items.length, "strategy", "strategies")) : undefined}
          columns={{
            items: STRATEGY_COLUMNS,
            visible,
            noRoom: columns.noRoom,
            onToggle: (id) => columns.toggle(id, STRATEGY_COLUMNS.map((column) => column.id)),
            onReset: columns.reset,
          }}
        />
        {marks.length > 0 ? (
          <Notice tone="info" icon="refresh" title="Saved since you opened this list">
            {marks.map(([name, mark]) => (mark === "new" ? `${name} is new` : `${name} has a new version`)).join("; ")}
          </Notice>
        ) : null}
        <DataTable
          label="Strategies"
          columns={tableColumns}
          rows={shown}
          rowKey={(row) => row.name}
          menuOpenRow={props.menuOpen}
          choice={columns}
          loading={loading}
          slow={state.slow}
          banner={banner}
          empty={nothing}
          onOpen={(row) => onNavigate(`/research/strategies/${encodeURIComponent(row.name)}`)}
          openLabel={(row) => `Open strategy ${row.name}`}
          fresh={(row) => fresh[row.name] !== undefined}
          sort={{ key: Object.entries(SORT_OF).find(([, sort]) => sort === place.sort)?.[0] ?? null, asc: place.sort === "name" || place.sort === "drawdown" ? place.sort === "name" : false, onSort: (key) => { const sort = SORT_OF[key]; if (sort) { props.onSort(sort); } } }}
          rowMenu={() => [
            {
              id: "verbs",
              items: [
                { id: "runs", label: "Where it runs", icon: "server" },
                { id: "results", label: "Open its results", icon: "chart" },
              ],
            },
          ]}
          onRowAction={(row, action) => onNavigate(`/research/strategies/${encodeURIComponent(row.name)}${action === "runs" ? "?view=runs" : ""}`)}
          copyId={(row) => row.name}
          footer={data && !empty && rows.length > 0 ? { page, pageSize: place.size, pageSizes: PAGE_SIZES, total: rows.length, onPage: props.onPage, onPageSize: props.onPageSize } : undefined}
        />
      </Stack>
    </Screen>
  );
}
