import type { ErrorView } from "../../design/contract/common";
import type { ColumnInfo, DataQuery, DataSort } from "../../design/contract/datasets";
import { Button, DataGrid, EmptyState, FilterChips, Grid, Menu, Notice, Select, Skeleton, Stack, Text, TextField, useDevice } from "../../design/primitives";
import { formatCount } from "../shared/format";
import { takesNoValue, type Filter } from "./address";
import { chipText, draftError, draftFor, filterColumns, kindOf, OP_WORDS, OPS_OF, type FilterDraft } from "./filters";
import { formatCell } from "./format";
import { PAGE_ROWS } from "./model";

// The Table view (Spec 16 section 18.13): pick the columns and the symbols, set a period, add a filter per
// column, sort by a header, and turn the pages. Every filter must hold at once.

export interface RowsState {
  /** The last rows that arrived: kept while the next ones load. */
  result: DataQuery | null;
  busy: boolean;
  error: ErrorView | null;
}

export interface FilterPaneProps {
  columns: readonly ColumnInfo[];
  symbols: readonly string[];
  /** The rows of the whole dataset. */
  datasetRows: number;
  shownColumns: readonly string[];
  shownSymbols: readonly string[];
  from: string | null;
  to: string | null;
  /** The days as typed; they reach the address once they are days. */
  typed: { from: string | null; to: string | null };
  filters: readonly Filter[];
  sort: DataSort | null;
  page: number;
  draft: FilterDraft | null;
  rows: RowsState;
  onColumns: (columns: string[]) => void;
  onSymbols: (symbols: string[]) => void;
  onPeriod: (from: string | null, to: string | null) => void;
  onPeriodText: (which: "from" | "to", text: string) => void;
  onDraft: (draft: FilterDraft) => void;
  onAdd: () => void;
  onRemove: (index: number) => void;
  onUnsort: () => void;
  onClear: () => void;
  onSort: (column: string) => void;
  onPage: (page: number) => void;
  onRetry: () => void;
  /** The toolbar above holds the symbols and the period (PC): only the columns are picked here. */
  bar?: boolean | undefined;
}

const SORT_CHIP = "sort";
const SYMBOL_CHIP = "symbol:";
const PERIOD_CHIP = "period";

export function isDay(text: string): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(Date.parse(`${text}T00:00:00Z`));
}

/** The title of a table with no row: a symbol that has none says so by name; anything else narrowing it is the filters. */
export function emptyTitle(symbols: readonly string[], narrowedBeyondSymbols: boolean): string {
  return symbols.length > 0 && !narrowedBeyondSymbols ? `No rows for ${symbols.join(", ")}` : "No rows match these filters.";
}

export function sortText(sort: DataSort): string {
  return `sorted by ${sort.column}, ${sort.desc ? "largest first" : "smallest first"}`;
}

export function periodText(from: string | null, to: string | null): string {
  return from && to ? `from ${from} to ${to}` : from ? `from ${from}` : `up to ${to ?? ""}`;
}

/** "Rows 51 to 100 of 8,736." and, when something narrows them, what the dataset holds. */
export function countLine(result: DataQuery, page: number, narrowed: boolean, datasetRows: number): string {
  const holds = `The dataset holds ${formatCount(datasetRows)}.`;
  if (result.total === 0) {
    return `0 matching rows. ${holds}`;
  }
  const first = (page - 1) * PAGE_ROWS + 1;
  const range = `Rows ${formatCount(first)} to ${formatCount(first + result.rows.length - 1)} of ${formatCount(result.total)}`;
  return narrowed ? `${range} matching. ${holds}` : `${range}.`;
}

function Builder(props: FilterPaneProps) {
  const { columns } = props;
  const draft = props.draft ?? draftFor(columns, "close");
  const column = columns.find((item) => item.name === draft.column);
  const kind = column ? kindOf(column) : "text";
  const error = draft.attempted ? (draftError(columns, draft) ?? undefined) : undefined;
  const { platform, widthClass } = useDevice();
  // On a phone the button has its own line: where the fields almost fill the width, a font that arrives late
  // would otherwise push it down and the rows with it.
  const phone = platform === "app" && widthClass === "phone";
  const add = <Button variant="secondary" icon="plus" label="Add filter" onPress={props.onAdd} />;
  const listed = draft.op === "in" || draft.op === "not_in";
  const example = kind === "time" ? "2024-03-01" : kind === "number" ? "40000" : (props.symbols[0] ?? "text");
  const placeholder = draft.op === "between" ? (kind === "time" ? "2024-03-01, 2024-03-31" : "40000, 50000") : listed ? `${example}, ...` : example;
  const fields = (
    <>
      <Select
        label="Column"
        value={draft.column}
        options={filterColumns(columns).map((item) => ({ value: item.name, label: item.name }))}
        onChange={(value) => props.onDraft(draftFor(columns, value))}
      />
      <Select
        label="Condition"
        value={draft.op}
        options={OPS_OF[kind].map((op) => ({ value: op, label: OP_WORDS[op] }))}
        onChange={(value) => props.onDraft({ ...draft, op: OPS_OF[kind].find((op) => op === value) ?? draft.op, attempted: false })}
      />
      {takesNoValue(draft.op) ? null : (
        <TextField
          label={draft.op === "between" ? "Two values" : listed ? "Values" : "Value"}
          value={draft.value}
          error={error}
          mono
          autoComplete="off"
          inputMode={kind === "number" && !listed && draft.op !== "between" ? "decimal" : "text"}
          placeholder={placeholder}
          onChange={(value) => props.onDraft({ ...draft, value, attempted: false })}
        />
      )}
    </>
  );
  return phone ? (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="end" wrap>
        {fields}
      </Stack>
      <Stack direction="row">{add}</Stack>
    </Stack>
  ) : (
    <Stack direction="row" gap={2} align="end" wrap>
      {fields}
      {add}
    </Stack>
  );
}

/** What of the dataset is looked at: its symbols, its period and its columns. */
function Scope(props: FilterPaneProps) {
  const { columns, shownColumns, shownSymbols } = props;
  const { platform, widthClass } = useDevice();
  const shown = shownColumns.length > 0 ? shownColumns : columns.map((column) => column.name);
  const toggle = (name: string) => {
    const next = shown.includes(name) ? shown.filter((item) => item !== name) : [...shown, name];
    const ordered = columns.map((column) => column.name).filter((item) => next.includes(item));
    if (ordered.length > 0) {
      props.onColumns(ordered.length === columns.length ? [] : ordered);
    }
  };
  const symbols = (
    <Select
      label="Symbols"
      searchable={props.symbols.length > 8}
      value=""
      placeholder={shownSymbols.length === 0 ? "All symbols" : `${shownSymbols.length} of ${formatCount(props.symbols.length)}`}
      options={props.symbols.filter((symbol) => !shownSymbols.includes(symbol)).map((symbol) => ({ value: symbol, label: symbol }))}
      onChange={(symbol) => props.onSymbols([...shownSymbols, symbol])}
    />
  );
  const period = (["from", "to"] as const).map((which) => (
    <TextField
      key={which}
      label={which === "from" ? "From day" : "To day"}
      mono
      value={props.typed[which] ?? props[which] ?? ""}
      placeholder="2024-03-01"
      maxLength={10}
      error={(props.typed[which]?.length ?? 0) === 10 && !isDay(props.typed[which] ?? "") ? "Write the day as 2024-03-01." : undefined}
      onChange={(text) => props.onPeriodText(which, text)}
    />
  ));
  const menu = (
    <Menu
      label="Columns shown"
      text={`Columns (${shown.length} of ${columns.length})`}
      groups={[{ id: "columns", items: columns.map((column) => ({ id: column.name, label: column.name, checked: shown.includes(column.name) })) }]}
      onPick={toggle}
    />
  );
  if (props.bar) {
    return menu;
  }
  // On a phone the two days share a line, under what picks the symbols and the columns.
  return platform === "app" && widthClass === "phone" ? (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="end" wrap>
        {symbols}
        {menu}
      </Stack>
      <Grid min={150} gap={2}>
        {period}
      </Grid>
    </Stack>
  ) : (
    <Stack direction="row" gap={2} align="end" wrap>
      {symbols}
      {period}
      {menu}
    </Stack>
  );
}

export function FilterPane(props: FilterPaneProps) {
  const { filters, sort, rows, shownSymbols, from, to } = props;
  const { platform } = useDevice();
  const { result } = rows;
  const narrowed = filters.length > 0 || shownSymbols.length > 0 || from !== null || to !== null;
  const chips = [
    ...shownSymbols.map((symbol) => ({ id: `${SYMBOL_CHIP}${symbol}`, label: `symbol ${symbol}` })),
    ...(from || to ? [{ id: PERIOD_CHIP, label: periodText(from, to) }] : []),
    ...filters.map((filter, index) => ({ id: String(index), label: chipText(filter) })),
    ...(sort ? [{ id: SORT_CHIP, label: sortText(sort) }] : []),
  ];
  const remove = (id: string) => {
    if (id === SORT_CHIP) {
      props.onUnsort();
    } else if (id === PERIOD_CHIP) {
      props.onPeriod(null, null);
    } else if (id.startsWith(SYMBOL_CHIP)) {
      props.onSymbols(shownSymbols.filter((symbol) => symbol !== id.slice(SYMBOL_CHIP.length)));
    } else {
      props.onRemove(Number(id));
    }
  };
  const pages = result ? Math.max(1, Math.ceil(result.total / PAGE_ROWS)) : 1;
  const dtypeOf = (index: number) => result?.dtypes[index] ?? "String";
  return (
    <Stack gap={3}>
      <Scope {...props} />
      <Builder {...props} />
      {chips.length > 0 ? <FilterChips label="Filters that are on" chips={chips} onRemove={remove} onClear={props.onClear} /> : null}
      {rows.error ? (
        <Notice tone="danger" title="The rows did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {rows.error.message}
        </Notice>
      ) : !result ? (
        <Skeleton label="Loading the rows" shape="table" rows={10} />
      ) : (
        <>
          <Text size="sm" tone="muted" announce>
            {rows.busy ? "Loading the rows..." : countLine(result, props.page, narrowed, props.datasetRows)}
          </Text>
          {result.total === 0 ? (
            <EmptyState icon="filter" title={emptyTitle(shownSymbols, filters.length > 0 || from !== null || to !== null)} headingLevel={2} action={{ label: "Clear filters", onPress: props.onClear, variant: "secondary" }}>
              <Text tone="muted">Every filter has to hold at once. Remove one, or clear them all to see every row.</Text>
            </EmptyState>
          ) : (
            <DataGrid
              label="Rows of the dataset"
              columns={result.columns.map((name, index) => ({ key: name, header: name, align: kindOf({ name, dtype: dtypeOf(index) }) === "number" ? "end" : "start" }))}
              rows={result.rows.map((row) => row.map((value, index) => formatCell(value, dtypeOf(index))))}
              sort={sort ? { key: sort.column, asc: !sort.desc } : null}
              onSort={props.onSort}
              visibleRows={platform === "pc" ? 18 : 14}
            />
          )}
          {pages > 1 ? (
            <Stack direction="row" gap={2} align="center" wrap>
              <Button variant="secondary" size="sm" label="Previous" context="page" disabled={props.page <= 1 || rows.busy} onPress={() => props.onPage(props.page - 1)} />
              <Text size="sm" tone="muted" variant="number">{`Page ${formatCount(props.page)} of ${formatCount(pages)}`}</Text>
              <Button variant="secondary" size="sm" label="Next" context="page" disabled={props.page >= pages || rows.busy} onPress={() => props.onPage(props.page + 1)} />
            </Stack>
          ) : null}
        </>
      )}
    </Stack>
  );
}
