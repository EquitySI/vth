import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { TradingOrder, TradingRows } from "../../design/contract/trading";
import { CellFill, CellLink, CellText, DataTable, EmptyState, ListToolbar, Menu, Notice, SideChip, Skeleton, Stack, StatusChip, Text, TypeChip, useColumnChoice, type DataColumn, type StatusTone } from "../../design/primitives";
import { CancelDialog } from "../order-ticket/Confirm";
import { CANCEL_UNKNOWN, LostAnswer } from "../order-ticket/LostAnswer";
import { isRefusal } from "../order-ticket/ticket";
import { formatDateTime, plural } from "../shared/format";
import type { FillNote } from "../trading-shared/changes";
import { FillNotices } from "../trading-shared/FillNotices";
import { TradingPage } from "../trading-shared/Page";
import { NothingRead, Unread, coverage, waitingFor } from "../trading-shared/Unread";
import { amount } from "../trading-shared/words";
import { NO_ORDER_FILTERS, ORDER_TYPES, RESULT_UNKNOWN, filterOrders, filledShare, knownFill, nextSort, orderKey, stateWords, sortAsc, sortKey, sortOrders, type OrderFilters, type OrderStateFilter } from "./model";

// Open and past orders of every account, one dense table. Filled and Target are two columns of figures, as the venue
// sends them, and Type is its own column. Cancel as the account's order ticket does: an open order, after the question,
// on a halted account too (it only lowers risk). A row whose fill or status moved since its account was last read is
// marked until the next read, and an order that filled more says so in a notice above the table.

export { NO_ORDER_FILTERS, filterOrders, orderKey, type OrderFilters, type OrderStateFilter };

export interface TradingOrdersViewProps {
  state: ScreenState<TradingRows>;
  filters: OrderFilters;
  /** The order the dialog asks about, by `orderKey`. */
  asking: string | null;
  cancelling: string | null;
  failure: ErrorView | null;
  onFilters: (filters: OrderFilters) => void;
  onRetry: () => void;
  onAccounts: () => void;
  onOpenAccount: (key: string) => void;
  onNewOrder: (key: string) => void;
  onRetryAccount: (key: string) => void;
  onAskCancel: (id: string | null) => void;
  onConfirmCancel: () => void;
  /** The rows (`orderKey`) the last read of their account moved: marked until the account is read again. */
  fresh?: ReadonlySet<string> | undefined;
  /** The orders that filled more since their account was last read. */
  fills?: readonly FillNote[] | undefined;
}

const ORDER_COLUMNS = [
  { id: "time", label: "Time" },
  { id: "account", label: "Account" },
  { id: "symbol", label: "Symbol", locked: true },
  { id: "side", label: "Side" },
  { id: "type", label: "Type" },
  { id: "price", label: "Price" },
  { id: "filled", label: "Filled" },
  { id: "target", label: "Target" },
  { id: "status", label: "Status" },
  { id: "id", label: "Client order id" },
];

const STATE_FILTER: { value: OrderStateFilter; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "partial", label: "Partly filled" },
  { value: "filled", label: "Filled" },
  { value: "cancelled", label: "Canceled" },
];

const TYPE_WORD: Record<string, string> = { MARKET: "Market", LIMIT: "Limit" };

const TYPE_TITLE: Record<string, string> = {
  MARKET: "Market: at the best price now",
  LIMIT: "Limit: at this price or better",
};

const SORTS: { value: string; label: string }[] = [
  { value: "", label: "Open first, newest first" },
  { value: "-time", label: "Time, newest first" },
  { value: "time", label: "Time, oldest first" },
  { value: "-price", label: "Price, high to low" },
  { value: "price", label: "Price, low to high" },
  { value: "-filled", label: "Filled, high to low" },
  { value: "filled", label: "Filled, low to high" },
  { value: "-target", label: "Target, high to low" },
  { value: "target", label: "Target, low to high" },
];

/** The status chip's tone: an order on the book is blue, a filled one green, a refused one red, a taken-back one grey. */
function toneOf(order: TradingOrder): StatusTone {
  if (order.status === "FILLED") {
    return "success";
  }
  if (order.status === "REJECTED") {
    return "danger";
  }
  if (order.status === RESULT_UNKNOWN) {
    return "warning";
  }
  return order.open ? "info" : "muted";
}

/** The orders the notice names; the others are counted, and each has its row. */
const NAMED = 3;

/** An order that was sent and whose answer never arrived must not be sent again: a second one could be a second order. */
function ResultUnknown({ orders }: { orders: readonly TradingOrder[] }) {
  if (orders.length === 0) {
    return null;
  }
  const more = orders.length - NAMED;
  return (
    <Notice tone="warning" title="Result unknown">
      <Stack gap={1}>
        <Text>vth asks the venue. Do not send it again.</Text>
        {orders.slice(0, NAMED).map((order) => (
          <Text key={orderKey(order)} size="sm" variant="mono" verbatim>{`${order.account} ${order.client_order_id}`}</Text>
        ))}
        {more > 0 ? <Text size="sm">{`and ${plural(more, "more order")}`}</Text> : null}
      </Stack>
    </Notice>
  );
}

/** A cancel that failed: refused, or without a definite answer, and then the order may still be open or be cancelled. */
function CancelFailed({ error }: { error: ErrorView }) {
  return isRefusal(error.code) ? (
    <Notice tone="danger" title="The order was not cancelled">{error.message}</Notice>
  ) : (
    <LostAnswer title={CANCEL_UNKNOWN.title} text={CANCEL_UNKNOWN.text} error={error} />
  );
}

/** A cell of an order whose id is all the PC knows. */
const EMPTY_CELL = <CellText tone="muted">-</CellText>;

function orderColumns(open: (account: string) => void): DataColumn<TradingOrder>[] {
  return [
    { id: "time", label: "Time", hint: "When the order last changed, UTC", priority: 2, width: 144, sortable: true, title: (o) => o.updated_at, render: (o) => <CellText tone="muted">{formatDateTime(o.updated_at)}</CellText> },
    { id: "account", label: "Account", priority: 2, width: 164, title: (o) => o.account, render: (o) => <CellText mono>{o.account}</CellText> },
    {
      id: "symbol",
      label: "Symbol",
      priority: 1,
      minWidth: 120,
      primary: true,
      title: (o) => o.symbol,
      render: (o, cell) => (
        <CellLink tab={cell.tab} label={`${o.symbol || o.client_order_id} of ${o.account}, open account`} onPress={() => open(o.account)}>
          {o.symbol || "-"}
        </CellLink>
      ),
    },
    { id: "side", label: "Side", priority: 1, width: 76, render: (o) => (o.bare ? EMPTY_CELL : <SideChip side={o.side} />) },
    { id: "type", label: "Type", priority: 2, width: 96, render: (o) => (o.bare ? EMPTY_CELL : <TypeChip label={TYPE_WORD[o.type] ?? o.type} title={TYPE_TITLE[o.type]} />) },
    { id: "price", label: "Price", hint: "The limit price, or the average price of a filled order", align: "end", priority: 1, width: 104, sortable: true, render: (o) => <CellText number>{amount(o.price)}</CellText> },
    { id: "filled", label: "Filled", hint: "How much of the target has filled", align: "end", priority: 1, width: 112, sortable: true, render: (o) => (knownFill(o) === null ? EMPTY_CELL : <CellFill ratio={filledShare(o)}>{amount(o.filled_qty)}</CellFill>) },
    { id: "target", label: "Target", hint: "The quantity asked for, in the venue's unit", align: "end", priority: 1, width: 104, sortable: true, render: (o) => <CellText number>{o.bare ? "-" : amount(o.qty)}</CellText> },
    { id: "status", label: "Status", priority: 1, width: 156, render: (o) => <StatusChip label={stateWords(o.status)} tone={toneOf(o)} /> },
    { id: "id", label: "Client order id", priority: 3, width: 220, title: (o) => o.client_order_id, render: (o) => <CellText mono tone="muted">{o.client_order_id}</CellText> },
  ];
}

export function TradingOrdersView(props: TradingOrdersViewProps) {
  const { state, filters, onFilters } = props;
  const choice = useColumnChoice("trading-orders");
  const accounts = state.data?.accounts ?? [];
  const asked = state.data?.orders.find((order) => orderKey(order) === props.asking) ?? null;
  const account = accounts.find((item) => item.key === asked?.account) ?? null;
  // The ticket sends from an account that is ready or live (Spec 16 section 18.41).
  const senders = accounts.filter((item) => item.status === "ready" || item.status === "live");
  const newOrder =
    senders.length > 0 ? (
      <Menu
        label="New order"
        icon="send"
        groups={[
          {
            id: "accounts",
            label: "Order ticket of",
            items: senders.map((item) => ({ id: item.key, label: `${item.key} (${item.environment === "LIVE" ? "Live" : "Sandbox"})` })),
          },
        ]}
        onPick={props.onNewOrder}
      />
    ) : null;
  return (
    <TradingPage title="Orders" state={state} onRetry={props.onRetry} onAccounts={props.onAccounts} action={newOrder}>
      {(book) => {
        const matching = sortOrders(filterOrders(book.orders, filters), filters.sort);
        const open = matching.filter((order) => order.open).length;
        const one = (value: string) => (value === "" || value === "all" ? [] : [value]);
        // An account that has not answered yet may have orders: with none to show, the list is still loading.
        const waiting = book.orders.length === 0 && waitingFor(book.accounts, "orders").length > 0;
        const read = coverage(book.accounts);
        const nothing =
          book.orders.length === 0 && read === "none" ? (
            <NothingRead part="orders" onAccounts={props.onAccounts} />
          ) : book.orders.length === 0 ? (
            <EmptyState icon="send" title={read === "all" ? "No orders yet" : "No orders in the accounts that were read"}>
              <Text tone="muted">An order sent from an account's ticket appears here.</Text>
            </EmptyState>
          ) : (
            <EmptyState icon="search" title="No order matches" action={{ label: "Clear filters", onPress: () => onFilters({ ...NO_ORDER_FILTERS, sort: filters.sort }), variant: "secondary" }}>
              <Text tone="muted">Change the search or a filter, or clear them to see every order.</Text>
            </EmptyState>
          );
        return (
          <Stack gap={2}>
            {props.failure ? <CancelFailed error={props.failure} /> : null}
            <ResultUnknown orders={book.orders.filter((order) => order.status === RESULT_UNKNOWN)} />
            <FillNotices fills={props.fills ?? []} />
            <Unread accounts={book.accounts} part="orders" onRetryAccount={props.onRetryAccount} />
            <ListToolbar
              label="Search and filter the orders"
              search={{ label: "Search orders", placeholder: "Search symbol or client order id", value: filters.symbol, onChange: (symbol) => onFilters({ ...filters, symbol }) }}
              filters={{
                fields: [
                  { id: "account", label: "Account", options: book.accounts.map((item) => ({ value: item.key, label: item.key })), values: one(filters.account) },
                  { id: "state", label: "Status", options: STATE_FILTER, values: one(filters.state) },
                  { id: "type", label: "Type", options: ORDER_TYPES.map((type) => ({ value: type, label: TYPE_WORD[type] ?? type })), values: one(filters.type) },
                ],
                onChange: (field, values) => {
                  const value = values[0] ?? "";
                  if (field === "account") {
                    onFilters({ ...filters, account: value });
                  } else if (field === "type") {
                    onFilters({ ...filters, type: value });
                  } else {
                    onFilters({ ...filters, state: (value || "all") as OrderStateFilter });
                  }
                },
                onClear: () => onFilters({ ...NO_ORDER_FILTERS, symbol: filters.symbol, sort: filters.sort }),
              }}
              sort={{ value: filters.sort, options: SORTS, onChange: (sort) => onFilters({ ...filters, sort }) }}
              count={`${plural(matching.length, "order")}, ${open} open`}
              columns={{
                items: ORDER_COLUMNS,
                visible: choice.wanted ?? ORDER_COLUMNS.filter((column) => column.id !== "id").map((column) => column.id),
                noRoom: choice.noRoom,
                onToggle: (id) => choice.toggle(id, ORDER_COLUMNS.map((column) => column.id)),
                onReset: choice.reset,
              }}
            />
            {waiting ? (
              <Skeleton label="Loading orders" shape="table" rows={8} slow={state.slow} />
            ) : (
              <DataTable
                label="Orders"
                columns={orderColumns(props.onOpenAccount)}
                rows={matching}
                rowKey={orderKey}
                choice={choice}
                sort={{ key: filters.sort === "" ? null : sortKey(filters.sort), asc: sortAsc(filters.sort), onSort: (column) => onFilters({ ...filters, sort: nextSort(filters.sort, column) }) }}
                empty={nothing}
                onOpen={(o) => props.onOpenAccount(o.account)}
                openLabel={(o) => `Open ${o.account}`}
                busyRow={(o) => props.cancelling === orderKey(o)}
                fresh={(o) => props.fresh?.has(orderKey(o)) ?? false}
                rowMenu={(o) => [
                  {
                    id: "verbs",
                    items: [
                      { id: "account", label: "Open its account", icon: "plug" },
                      ...(o.open
                        ? [{ id: "cancel", label: props.cancelling === orderKey(o) ? "Cancelling..." : "Cancel order", icon: "close" as const, danger: true, disabled: props.cancelling !== null }]
                        : []),
                    ],
                  },
                ]}
                onRowAction={(o, action) => (action === "cancel" ? props.onAskCancel(orderKey(o)) : props.onOpenAccount(o.account))}
                copyId={(o) => o.client_order_id}
                footer={{ total: matching.length, noun: "orders" }}
              />
            )}
            {asked && account ? (
              <CancelDialog account={account} order={{ ...asked, venue_order_id: null }} quote={account.currency} onDismiss={() => props.onAskCancel(null)} onConfirm={props.onConfirmCancel} />
            ) : null}
          </Stack>
        );
      }}
    </TradingPage>
  );
}
