import type { PositionsBySymbol } from "../../api/trading";
import type { ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingRows } from "../../design/contract/trading";
import { CellIndent, CellLine, CellLink, CellText, CellToggle, DataTable, EmptyState, ListToolbar, Notice, Segmented, Skeleton, Stack, Text, useColumnChoice, type DataColumn } from "../../design/primitives";
import { plural } from "../shared/format";
import { TradingPage } from "../trading-shared/Page";
import { positionRowKey } from "../trading-shared/changes";
import { NOT_YET, NOT_YET_WHY, amount, withCurrency } from "../trading-shared/words";
import {
  NO_POSITION_FILTERS,
  accountRows,
  filterPositions,
  filterSymbols,
  mixedSymbols,
  nextSort,
  sideOf,
  sortAsc,
  sortKey,
  symbolRows,
  type PositionFilters,
  type PositionRow,
  type PositionsBy,
} from "./model";

// The positions of every account, by account (an account a group, read from its own snapshot) or by symbol (one row for
// a symbol and currency, its quantity summed over the accounts that hold it by `connectors positions --by symbol`).
// Money of two currencies is never added, and a position's own prices carry no currency label: the instrument's quote
// currency is named nowhere (Spec 16 section 13.4). Unrealized P&L and the mark of a symbol over its accounts read "Not
// available yet": no command gives them. A position whose quantity or mark moved since its account was last read is marked.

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
  { id: "value", label: "Value" },
  { id: "pnl", label: "Unrealized P&L" },
  { id: "accounts", label: "Accounts" },
];

const SORTS: { value: string; label: string }[] = [
  { value: "", label: "The view's own order" },
  { value: "symbol", label: "Symbol, A to Z" },
  { value: "-symbol", label: "Symbol, Z to A" },
  { value: "-qty", label: "Net quantity, high to low" },
  { value: "qty", label: "Net quantity, low to high" },
  { value: "-value", label: "Value, high to low" },
  { value: "value", label: "Value, low to high" },
];

const SIDE_FILTER = [
  { value: "long", label: "Long" },
  { value: "short", label: "Short" },
];

const sideWord = (qty: string): string => (sideOf(qty) === "long" ? "Long" : "Short");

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
  const figure = (row: PositionRow, read: (p: Extract<PositionRow, { kind: "position" }>["position"]) => string | null, sum: (r: Extract<PositionRow, { kind: "symbol" }>["row"]) => string | null) =>
    row.kind === "position" ? <CellText number>{amount(read(row.position))}</CellText> : row.kind === "symbol" ? <CellText number>{amount(sum(row.row))}</CellText> : null;
  const qtyOf = (row: PositionRow): string | null => (row.kind === "position" ? row.position.qty : row.kind === "symbol" ? row.row.qty : null);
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
        const qty = qtyOf(row);
        return qty === null ? null : <CellText>{sideWord(qty)}</CellText>;
      },
    },
    { id: "qty", label: "Net quantity", hint: "Negative is short", align: "end", priority: 1, width: 120, sortable: true, render: (row) => figure(row, (p) => p.qty, (r) => r.qty) },
    { id: "avg", label: "Average price", align: "end", priority: 2, width: 124, render: (row) => figure(row, (p) => p.avg_price, (r) => r.avg_price) },
  ];
  columns.push({
    id: "mark",
    label: "Mark price",
    hint: by === "symbol" ? NOT_YET_WHY : "The last price the venue gave",
    align: "end",
    priority: 2,
    width: 132,
    render: (row) =>
      row.kind === "position" ? <CellText number>{amount(row.position.market_price)}</CellText> : row.kind === "symbol" ? <CellText tone="muted">{NOT_YET}</CellText> : null,
  });
  columns.push({
    id: "value",
    label: "Value",
    hint: by === "symbol" ? "Summed over the accounts, in their currency" : "Quantity times mark price, as the venue gives it",
    align: "end",
    priority: 1,
    width: 150,
    sortable: true,
    render: (row) =>
      row.kind === "position" ? (
        <CellText number>{amount(row.position.market_value)}</CellText>
      ) : row.kind === "symbol" ? (
        <CellText number>{withCurrency(row.row.market_value, row.row.currency)}</CellText>
      ) : row.kind === "group" ? (
        <CellText tone="muted">{row.account.equity === null ? "" : `Equity ${withCurrency(row.account.equity, row.account.currency)}`}</CellText>
      ) : null,
  });
  columns.push({
    id: "pnl",
    label: "Unrealized P&L",
    hint: NOT_YET_WHY,
    align: "end",
    priority: 2,
    width: 140,
    render: (row) => (row.kind === "position" || row.kind === "symbol" ? <CellText tone="muted">{NOT_YET}</CellText> : null),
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

/** The accounts whose positions are not in the table: still being read, failed (with their own Retry), or needing a sign-in. */
function Unread({ accounts, onRetryAccount }: { accounts: readonly TradingAccount[]; onRetryAccount: (key: string) => void }) {
  const failed = accounts.filter((account) => account.read === "failed");
  const reading = accounts.filter((account) => account.read === "reading" && account.positions === null);
  const signIn = accounts.filter((account) => account.read === "not_read");
  return (
    <>
      {failed.map((account) => (
        <Notice key={account.key} tone="warning" title={`${account.key} could not be read`} action={{ label: "Retry", onPress: () => onRetryAccount(account.key) }}>
          {account.error?.message ?? "The read failed."}
        </Notice>
      ))}
      {reading.length > 0 ? <Text size="sm" tone="muted">{`Reading ${reading.map((account) => account.key).join(", ")}...`}</Text> : null}
      {signIn.length > 0 ? <Text size="sm" tone="muted">{`Not read, needs sign-in: ${signIn.map((account) => account.key).join(", ")}`}</Text> : null}
    </>
  );
}

export function TradingPositionsView(props: TradingPositionsViewProps) {
  const { state, filters, onFilters, symbols } = props;
  const by = filters.by;
  const choice = useColumnChoice(`trading-positions-${by}`);
  return (
    <TradingPage title="Positions" state={state} onRetry={props.onRetry} onAccounts={props.onAccounts}>
      {(book) => {
        const none = (value: string) => (value === "" ? [] : [value]);
        const summed = symbols?.data?.positions ?? [];
        const held = by === "symbol" ? summed.length : book.positions.length;
        const accounts = by === "symbol" ? [...new Set(summed.flatMap((row) => row.accounts))].sort() : [...new Set(book.positions.map((p) => p.account))];
        const byAccount = filterPositions(book.positions, filters);
        const bySymbol = filterSymbols(symbols?.data?.positions ?? [], filters);
        const rows = by === "account" ? accountRows(book.accounts, byAccount, filters.sort, props.toggled) : symbolRows(bySymbol, filters.sort, props.toggled);
        const count = by === "account" ? byAccount.length : bySymbol.length;
        const nothing =
          held === 0 ? (
            <EmptyState icon="layers" title="No positions">
              <Text tone="muted">Every account that was read is flat.</Text>
            </EmptyState>
          ) : (
            <EmptyState icon="search" title="No position matches" action={{ label: "Clear filters", onPress: () => onFilters({ ...NO_POSITION_FILTERS, by, sort: filters.sort }), variant: "secondary" }}>
              <Text tone="muted">Change the search or a filter, or clear them to see every position.</Text>
            </EmptyState>
          );
        const mixed = by === "symbol" && symbols?.data ? mixedSymbols(symbols.data) : [];
        const table =
          by === "symbol" && symbols && !symbols.data ? (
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
              fresh={(row) => row.kind === "position" && (props.fresh?.has(positionRowKey(row.position)) ?? false)}
              empty={nothing}
              onOpen={(row) => (row.kind === "group" || row.kind === "symbol" ? props.onToggle(row.key) : props.onOpenAccount(row.kind === "child" ? row.account : row.position.account))}
              openLabel={(row) =>
                row.kind === "group"
                  ? `${row.open ? "Close" : "Open"} ${row.account.key}`
                  : row.kind === "symbol"
                    ? `${row.open ? "Close" : "Open"} ${row.row.symbol}`
                    : `Open ${row.kind === "child" ? row.account : row.position.account}`
              }
              footer={{ total: count, noun: "positions" }}
            />
          );
        return (
          <Stack gap={2}>
            {by === "account" ? <Unread accounts={book.accounts} onRetryAccount={props.onRetryAccount} /> : null}
            {by === "symbol" && symbols?.data
              ? symbols.data.errors.map((error) => (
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
              count={plural(count, "position")}
              columns={{
                items: COLUMNS.filter((column) => by === "symbol" || column.id !== "accounts"),
                visible: choice.wanted ?? COLUMNS.map((column) => column.id),
                noRoom: choice.noRoom,
                onToggle: (id) => choice.toggle(id, COLUMNS.map((column) => column.id)),
                onReset: choice.reset,
              }}
            />
            {mixed.length > 0 ? <Text size="sm" tone="muted">{`Held in more than one currency, one row each: ${mixed.join(", ")}. Money of two currencies is not added.`}</Text> : null}
            {table}
          </Stack>
        );
      }}
    </TradingPage>
  );
}
