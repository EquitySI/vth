import type { PositionsBySymbol } from "../../api/trading";
import type { ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingPosition, TradingRows } from "../../design/contract/trading";
import { CellIndent, CellLine, CellLink, CellText, CellToggle, DataTable, EmptyState, HintButton, ListToolbar, Notice, Segmented, Skeleton, Stack, Text, useColumnChoice, type DataColumn } from "../../design/primitives";
import { plural } from "../shared/format";
import { TradingPage } from "../trading-shared/Page";
import { positionRowKey } from "../trading-shared/changes";
import { NothingRead, Unread, coverage, waitingFor } from "../trading-shared/Unread";
import { PnlFigure } from "../trading-live/TradingLiveView";
import { NOT_ALL_READ, NO_AVERAGE, amount, answered, markLines, signed, sumReason, sumsText, withCurrency } from "../trading-shared/words";
import {
  NO_POSITION_FILTERS,
  accountRows,
  filterPositions,
  filterSymbols,
  isMixed,
  nextSort,
  pnlTotals,
  sideOf,
  sortAsc,
  sortKey,
  symbolRows,
  symbolsOf,
  valueTotals,
  type PositionFilters,
  type PositionRow,
  type PositionsBy,
  type SymbolRow,
  type Total,
} from "./model";

// The positions of every account, by account (an account a group with its value, read from its own snapshot) or by symbol
// (one row for a symbol, its quantity summed over the accounts that hold it by `connectors positions --by symbol`, each
// account's own position under it). Money of two currencies is never added: a total is one for each currency, and a symbol
// held in two says "mixed currencies" and has no value. A value is in the currency of its account; a position's own prices
// carry no label. The mark, the average and the unrealized P&L are the PC's (Spec 33 section 10.3): one that cannot be known
// is a dash that says why.
// A position whose quantity or mark moved since its account was last read is marked.

export { NO_POSITION_FILTERS, type PositionFilters, type PositionsBy };

export interface TradingPositionsViewProps {
  state: ScreenState<TradingRows>;
  /** By symbol: the server's sums; null while the view is by account. */
  symbols: ScreenState<PositionsBySymbol> | null;
  filters: PositionFilters;
  /** The groups the person closed (by account) or the symbols the person opened (by symbol): their row keys. */
  toggled: ReadonlySet<string>;
  onFilters: (filters: PositionFilters) => void;
  onToggle: (key: string) => void;
  onRetry: () => void;
  onRetryAccount: (key: string) => void;
  onRetrySymbols: () => void;
  onAccounts: () => void;
  onOpenAccount: (key: string) => void;
  /** The positions (`account/symbol`) the last read of their account moved: marked until the account is read again. */
  fresh?: ReadonlySet<string> | undefined;
}

const BY: { value: PositionsBy; label: string }[] = [
  { value: "account", label: "By account" },
  { value: "symbol", label: "By symbol" },
];

const COLUMNS = [
  { id: "symbol", label: "Symbol", locked: true },
  { id: "side", label: "Side" },
  { id: "qty", label: "Net quantity" },
  { id: "avg", label: "Average price" },
  { id: "mark", label: "Mark price" },
  { id: "pnl", label: "Unrealized P&L" },
  { id: "value", label: "Value" },
  { id: "accounts", label: "Accounts" },
];

const SORTS: { value: string; label: string }[] = [
  { value: "", label: "The view's own order" },
  { value: "symbol", label: "Symbol, A to Z" },
  { value: "-symbol", label: "Symbol, Z to A" },
  { value: "-qty", label: "Net quantity, high to low" },
  { value: "qty", label: "Net quantity, low to high" },
  { value: "-mark", label: "Mark price, high to low" },
  { value: "mark", label: "Mark price, low to high" },
  { value: "-value", label: "Value, high to low" },
  { value: "value", label: "Value, low to high" },
];

const SIDE_FILTER = [
  { value: "long", label: "Long" },
  { value: "short", label: "Short" },
];

const sideWord = (qty: string): string => (sideOf(qty) === "long" ? "Long" : "Short");

const MIXED = "mixed currencies";
const mixedWhy = (row: SymbolRow): string | undefined =>
  isMixed(row) ? `${row.symbol} is held in ${row.currencies.join(" and ")}. Money of two currencies is not added.` : undefined;

const totalText = (totals: readonly Total[]): string => (totals.length === 0 ? "-" : totals.map(({ total, currency }) => withCurrency(total, currency)).join(" · "));

/** The line over the table: the value and the unrealized P&L of the positions shown. It is a total over accounts, so it needs
 * every one of them; the reason of a dash is beside it. */
function totalLine(positions: readonly TradingPosition[], accounts: readonly TradingAccount[]): string {
  if (answered(accounts) !== "all") {
    return `Value and unrealized P&L: ${NOT_ALL_READ}`;
  }
  const value = valueTotals(positions, accounts);
  const pnl = pnlTotals(positions, accounts);
  const why = sumReason(pnl);
  return `Value ${totalText(value)} · Unrealized P&L ${sumsText(pnl, signed)}${why ? ` (${why})` : ""}${pnl.length > 1 ? ". Each currency has its own total; they are never added." : ""}`;
}

/** The account's own position of a row, when it has one. */
const ownOf = (row: PositionRow): TradingPosition | null => (row.kind === "position" || row.kind === "child" ? row.position : null);

/** Whether the venue gives no average price: a symbol's own is then no price either. */
const noAverage = (row: PositionRow): boolean => (row.kind === "symbol" ? row.row.unknown?.unrealized_pnl === "no_average_price" : ownOf(row)?.average_source === null);

function columnsOf(by: PositionsBy, props: Pick<TradingPositionsViewProps, "onToggle" | "onOpenAccount">): DataColumn<PositionRow>[] {
  const lead = (row: PositionRow, tab: 0 | -1) => {
    switch (row.kind) {
      case "group": {
        const count = plural(row.positions.length, "position");
        return (
          <CellLine>
            <CellToggle expanded={row.open} label={`${row.account.key}, ${count}`} tab={tab} onPress={() => props.onToggle(row.key)}>
              {row.account.key}
            </CellToggle>
            <CellText tone="muted">{count}</CellText>
          </CellLine>
        );
      }
      case "position":
        return (
          <CellIndent>
            <CellText strong>{row.position.symbol}</CellText>
          </CellIndent>
        );
      case "symbol":
        return <CellText strong>{row.row.symbol}</CellText>;
      case "child":
        return (
          <CellIndent>
            <CellLink tab={tab} label={`${row.account}, open its account`} onPress={() => props.onOpenAccount(row.account)}>
              {row.account}
            </CellLink>
          </CellIndent>
        );
    }
  };
  const figure = (row: PositionRow, read: (p: TradingPosition) => string | null, sum: (r: SymbolRow) => string | null) => {
    if (row.kind === "group") {
      return null;
    }
    const own = ownOf(row);
    return <CellText number>{amount(row.kind === "symbol" ? sum(row.row) : own ? read(own) : null)}</CellText>;
  };
  const sideText = (row: PositionRow): string | null => {
    if (row.kind === "symbol") {
      return new Set(row.positions.map((position) => sideOf(position.qty))).size > 1 ? "Net" : sideWord(row.row.qty);
    }
    const own = ownOf(row);
    return own ? sideWord(own.qty) : null;
  };
  const columns: DataColumn<PositionRow>[] = [
    {
      id: "symbol",
      label: "Symbol",
      priority: 1,
      minWidth: 190,
      sortable: true,
      primary: true,
      title: (row) => (row.kind === "group" ? row.account.key : row.kind === "symbol" ? row.row.symbol : row.kind === "child" ? row.account : row.position.symbol),
      render: (row, cell) => lead(row, cell.tab),
    },
    {
      id: "side",
      label: "Side",
      priority: 2,
      width: 80,
      render: (row) => {
        const side = sideText(row);
        return side === null ? null : <CellText>{side}</CellText>;
      },
    },
    { id: "qty", label: "Net quantity", hint: "Negative is short", align: "end", priority: 1, width: 120, sortable: true, render: (row) => figure(row, (p) => p.qty, (r) => r.qty) },
    {
      id: "avg",
      label: "Average price",
      align: "end",
      priority: 2,
      width: 148,
      render: (row) => (noAverage(row) ? <CellText tone="muted">{NO_AVERAGE}</CellText> : figure(row, (p) => p.avg_price, (r) => r.avg_price)),
    },
  ];
  columns.push({
    id: "mark",
    label: "Mark price",
    hint: by === "symbol" ? "The newest price of its accounts" : "The last price the venue gave",
    align: "end",
    priority: 2,
    width: 132,
    sortable: true,
    render: (row) => {
      const mark = row.kind === "symbol" ? row.row : ownOf(row);
      if (row.kind === "symbol" && isMixed(row.row)) {
        return <CellText tone="muted">{MIXED}</CellText>;
      }
      const price = figure(row, (p) => p.market_price, (r) => r.market_price);
      const lines = mark ? markLines(mark) : [];
      return lines.length === 0 ? price : <HintButton lines={lines}>{price}</HintButton>;
    },
  });
  columns.push({
    id: "pnl",
    label: "Unrealized P&L",
    hint: "Profit or loss on what is still held",
    align: "end",
    priority: 2,
    width: 140,
    title: (row) => (row.kind === "symbol" ? mixedWhy(row.row) : undefined),
    render: (row) => {
      switch (row.kind) {
        case "group":
          return row.pnl.map((sum) => <PnlFigure key={sum.currency} value={sum.total} why={sum.why} currency={sum.currency} strong />);
        case "symbol":
          return isMixed(row.row) ? <CellText tone="muted">{MIXED}</CellText> : <PnlFigure value={row.row.unrealized_pnl} why={row.row.unknown?.unrealized_pnl} currency={row.row.currency} />;
        case "child":
          return row.position ? <PnlFigure value={row.position.unrealized_pnl} why={row.position.unknown?.unrealized_pnl} currency={row.currency} /> : <CellText number>{amount(null)}</CellText>;
        case "position":
          return <PnlFigure value={row.position.unrealized_pnl} why={row.position.unknown?.unrealized_pnl} />;
      }
    },
  });
  columns.push({
    id: "value",
    label: "Value",
    hint: "Quantity times mark price, in the account's currency",
    align: "end",
    priority: 1,
    width: 150,
    sortable: true,
    title: (row) => (row.kind === "symbol" ? mixedWhy(row.row) : undefined),
    render: (row) => {
      switch (row.kind) {
        case "group":
          return <CellText number strong>{totalText(row.value)}</CellText>;
        case "symbol":
          return isMixed(row.row) ? <CellText tone="muted">{MIXED}</CellText> : <CellText number>{withCurrency(row.row.market_value, row.row.currency)}</CellText>;
        case "child":
          return <CellText number>{withCurrency(row.position?.market_value ?? null, row.currency)}</CellText>;
        case "position":
          return <CellText number>{amount(row.position.market_value)}</CellText>;
      }
    },
  });
  if (by === "symbol") {
    columns.push({
      id: "accounts",
      label: "Accounts",
      hint: "How many accounts hold it",
      priority: 1,
      width: 120,
      sortable: true,
      render: (row, cell) =>
        row.kind === "symbol" ? (
          <CellToggle plain expanded={row.open} tab={cell.tab} label={`${plural(row.row.accounts.length, "account")} of ${row.row.symbol}`} onPress={() => props.onToggle(row.key)}>
            {plural(row.row.accounts.length, "account")}
          </CellToggle>
        ) : null,
    });
  }
  return columns;
}

export function TradingPositionsView(props: TradingPositionsViewProps) {
  const { state, filters, onFilters, symbols } = props;
  const by = filters.by;
  const choice = useColumnChoice(`trading-positions-${by}`);
  return (
    <TradingPage title="Positions" state={state} onRetry={props.onRetry} onAccounts={props.onAccounts}>
      {(book) => {
        const none = (value: string) => (value === "" ? [] : [value]);
        const summed = symbolsOf(symbols?.data?.positions ?? []);
        const held = by === "symbol" ? summed.length : book.positions.length;
        const accounts = by === "symbol" ? [...new Set(summed.flatMap((row) => row.accounts))].sort() : [...new Set(book.positions.map((p) => p.account))];
        const bySymbol = filterSymbols(summed, filters);
        const shown = new Set(bySymbol.map((row) => row.symbol));
        // By symbol a row stands for every account that holds it, so its positions follow the symbol and not their own side.
        const matching =
          by === "account" ? filterPositions(book.positions, filters) : book.positions.filter((position) => shown.has(position.symbol) && (filters.account === "" || position.account === filters.account));
        const rows = by === "account" ? accountRows(book.accounts, matching, filters.sort, props.toggled) : symbolRows(bySymbol, book.positions, book.accounts, filters.sort, props.toggled);
        const holders = by === "account" ? matching.map((position) => position.account) : bySymbol.flatMap((row) => row.accounts);
        const inTotal = book.accounts.filter((account) => filters.account === "" || account.key === filters.account);
        const flat = book.accounts.filter((account) => account.read === "read" && account.positions === 0);
        // An account that has not answered yet may hold something: with nothing to show, the list is still loading.
        const waiting = by === "account" && held === 0 && waitingFor(book.accounts, "positions").length > 0;
        const read = coverage(book.accounts);
        const nothing =
          held === 0 && read === "none" ? (
            <NothingRead part="positions" onAccounts={props.onAccounts} />
          ) : held === 0 ? (
            <EmptyState icon="layers" title="No positions">
              <Text tone="muted">{read === "all" ? "Every account is flat." : "Every account that was read is flat."}</Text>
            </EmptyState>
          ) : (
            <EmptyState icon="search" title="No position matches" action={{ label: "Clear filters", onPress: () => onFilters({ ...NO_POSITION_FILTERS, by, sort: filters.sort }), variant: "secondary" }}>
              <Text tone="muted">Change the search or a filter, or clear them to see every position.</Text>
            </EmptyState>
          );
        const moved = (position: TradingPosition): boolean => props.fresh?.has(positionRowKey(position)) ?? false;
        const table =
          waiting ? (
            <Skeleton label="Loading positions" shape="table" rows={8} slow={state.slow} />
          ) : by === "symbol" && symbols && !symbols.data ? (
            symbols.status === "error" ? (
              <Notice tone="danger" title="The positions by symbol did not load" action={{ label: "Try again", onPress: props.onRetrySymbols }}>
                {symbols.error?.message ?? "The PC did not answer."}
              </Notice>
            ) : (
              <Skeleton label="Loading the positions by symbol" shape="table" rows={6} slow={symbols.slow} />
            )
          ) : (
            <DataTable
              label={by === "account" ? "Positions by account" : "Positions by symbol"}
              columns={columnsOf(by, props)}
              rows={rows}
              rowKey={(row) => row.key}
              choice={choice}
              sort={{ key: filters.sort === "" ? null : sortKey(filters.sort), asc: sortAsc(filters.sort), onSort: (column) => onFilters({ ...filters, sort: nextSort(filters.sort, column) }) }}
              heading={(row) => row.kind === "group"}
              fresh={(row) => (row.kind === "symbol" ? row.positions.some(moved) : row.kind === "group" ? false : row.position !== null && moved(row.position))}
              empty={nothing}
              onOpen={(row) => (row.kind === "group" || row.kind === "symbol" ? props.onToggle(row.key) : props.onOpenAccount(row.kind === "child" ? row.account : row.position.account))}
              openLabel={(row) =>
                row.kind === "group"
                  ? `${row.open ? "Close" : "Open"} ${row.account.key}`
                  : row.kind === "symbol"
                    ? `${row.open ? "Close" : "Open"} ${row.row.symbol}`
                    : `Open ${row.kind === "child" ? row.account : row.position.account}`
              }
              rowMenu={(row) => [
                {
                  id: "verbs",
                  items: [
                    ...(row.kind === "group" || row.kind === "symbol"
                      ? [{ id: "toggle", label: row.open ? "Close the rows" : "Open the rows", icon: row.open ? ("chevronDown" as const) : ("chevronRight" as const) }]
                      : []),
                    ...(row.kind === "symbol" ? [] : [{ id: "account", label: "Open its account", icon: "plug" as const }]),
                  ],
                },
              ]}
              onRowAction={(row, action) => {
                if (action === "toggle") {
                  props.onToggle(row.key);
                } else if (row.kind !== "symbol") {
                  props.onOpenAccount(row.kind === "group" ? row.account.key : row.kind === "child" ? row.account : row.position.account);
                }
              }}
              footer={{ total: holders.length, noun: "positions" }}
            />
          );
        // An account that was not asked is named by `Unread` already.
        const unread = (symbols?.data?.errors ?? []).filter((error) => !book.accounts.some((account) => account.key === error.key && account.read === "not_read"));
        return (
          <Stack gap={2}>
            {/* By symbol the server says which accounts it could not read, below. */}
            <Unread accounts={by === "account" ? book.accounts : book.accounts.filter((account) => account.read !== "failed")} part="positions" onRetryAccount={props.onRetryAccount} />
            {by === "symbol" && symbols?.data
              ? unread.map((error) => (
                  <Notice key={error.key} tone="warning" title={`${error.key} could not be read`} action={{ label: "Retry", onPress: props.onRetrySymbols }}>
                    {error.message}
                  </Notice>
                ))
              : null}
            <ListToolbar
              label="Search and filter the positions"
              lead={<Segmented label="Group positions" value={by} options={BY} onChange={(value) => onFilters({ ...filters, by: value as PositionsBy, sort: "" })} />}
              search={{ label: "Search positions", placeholder: "Search symbol", value: filters.symbol, onChange: (symbol) => onFilters({ ...filters, symbol }) }}
              filters={{
                fields: [
                  { id: "account", label: "Account", options: accounts.map((key) => ({ value: key, label: key })), values: none(filters.account) },
                  { id: "side", label: "Side", options: SIDE_FILTER, values: none(filters.side) },
                ],
                onChange: (field, values) => onFilters(field === "account" ? { ...filters, account: values[0] ?? "" } : { ...filters, side: values[0] ?? "" }),
                onClear: () => onFilters({ ...NO_POSITION_FILTERS, by, symbol: filters.symbol, sort: filters.sort }),
              }}
              sort={{ value: filters.sort, options: SORTS, onChange: (sort) => onFilters({ ...filters, sort }) }}
              count={`${plural(holders.length, "position")}, ${plural(new Set(holders).size, "account")}`}
              columns={{
                items: COLUMNS.filter((column) => by === "symbol" || column.id !== "accounts"),
                visible: choice.wanted ?? COLUMNS.map((column) => column.id),
                noRoom: choice.noRoom,
                onToggle: (id) => choice.toggle(id, COLUMNS.map((column) => column.id)),
                onReset: choice.reset,
              }}
            />
            {matching.length > 0 && answered(inTotal) !== "reading" ? <Text size="sm" tone="muted">{totalLine(matching, inTotal)}</Text> : null}
            {table}
            {flat.length > 0 ? <Text size="sm" tone="muted">{`No position: ${flat.map((account) => account.key).join(", ")}`}</Text> : null}
          </Stack>
        );
      }}
    </TradingPage>
  );
}
