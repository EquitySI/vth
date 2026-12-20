import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingOrder, TradingRows } from "../../design/contract/trading";
import { CellFill, CellLink, CellText, DataTable, EmptyState, ListToolbar, Menu, Notice, SideChip, Stack, StatusChip, Text, TypeChip, useColumnChoice, type DataColumn, type StatusTone } from "../../design/primitives";
import { orderStatusWords } from "../account-detail/format";
import { CancelDialog } from "../order-ticket/Confirm";
import { formatDateTime, plural } from "../shared/format";
import type { FillNote } from "../trading-shared/changes";
import { FillNotices } from "../trading-shared/FillNotices";
import { TradingPage } from "../trading-shared/Page";
import { amount } from "../trading-shared/words";
import { NO_ORDER_FILTERS, ORDER_TYPES, filterOrders, filledShare, nextSort, orderKey, sortAsc, sortKey, sortOrders, type OrderFilters, type OrderStateFilter } from "./model";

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
  return order.open ? "info" : "muted";
}

function orderColumns(open: (account: string) => void): DataColumn<TradingOrder>[] {
  return [
    { id: "time", label: "Time", hint: "When the order last changed, UTC", priority: 2, width: 160, sortable: true, render: (o) => <CellText tone="muted">{formatDateTime(o.updated_at)}</CellText> },
    { id: "account", label: "Account", priority: 2, width: 170, title: (o) => o.account, render: (o) => <CellText mono>{o.account}</CellText> },
    {
      id: "symbol",
      label: "Symbol",
      priority: 1,
      minWidth: 120,
      primary: true,
      title: (o) => o.symbol,
      render: (o, cell) => (
        <CellLink tab={cell.tab} label={`${o.symbol} of ${o.account}, open account`} onPress={() => open(o.account)}>
          {o.symbol}
        </CellLink>
      ),
    },
    { id: "side", label: "Side", priority: 1, width: 76, render: (o) => <SideChip side={o.side} /> },
    { id: "type", label: "Type", priority: 2, width: 96, render: (o) => <TypeChip label={TYPE_WORD[o.type] ?? o.type} title={TYPE_TITLE[o.type]} /> },
    { id: "price", label: "Price", hint: "The limit price, or the average price of a filled order", align: "end", priority: 1, width: 104, sortable: true, render: (o) => <CellText number>{amount(o.price)}</CellText> },
    { id: "filled", label: "Filled", hint: "How much of the target has filled", align: "end", priority: 1, width: 112, sortable: true, render: (o) => <CellFill ratio={filledShare(o)}>{amount(o.filled_qty)}</CellFill> },
    { id: "target", label: "Target", hint: "The quantity asked for, in the venue's unit", align: "end", priority: 1, width: 104, sortable: true, render: (o) => <CellText number>{amount(o.qty)}</CellText> },
    { id: "status", label: "Status", priority: 1, width: 124, render: (o) => <StatusChip label={orderStatusWords(o.status)} tone={toneOf(o)} /> },
    { id: "id", label: "Client order id", priority: 3, width: 220, title: (o) => o.client_order_id, render: (o) => <CellText mono tone="muted">{o.client_order_id}</CellText> },
  ];
}

/** The accounts whose orders are not on the list: still being read, failed (with their own Retry), or needing a sign-in. */
function Unread({ accounts, onRetryAccount }: { accounts: readonly TradingAccount[]; onRetryAccount: (key: string) => void }) {
  const failed = accounts.filter((account) => account.read === "failed");
  const reading = accounts.filter((account) => account.read === "reading");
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
        const nothing =
          book.orders.length === 0 ? (
            <EmptyState icon="send" title="No orders yet">
              <Text tone="muted">An order sent from an account's ticket appears here.</Text>
            </EmptyState>
          ) : (
            <EmptyState icon="search" title="No order matches" action={{ label: "Clear filters", onPress: () => onFilters({ ...NO_ORDER_FILTERS, sort: filters.sort }), variant: "secondary" }}>
              <Text tone="muted">Change the search or a filter, or clear them to see every order.</Text>
            </EmptyState>
          );
        return (
          <Stack gap={2}>
            {props.failure ? <Notice tone="danger" title="The order was not cancelled">{props.failure.message}</Notice> : null}
            <FillNotices fills={props.fills ?? []} />
            <Unread accounts={book.accounts} onRetryAccount={props.onRetryAccount} />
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
            {asked && account ? (
              <CancelDialog account={account} order={{ ...asked, venue_order_id: null }} quote={account.currency} onDismiss={() => props.onAskCancel(null)} onConfirm={props.onConfirmCancel} />
            ) : null}
          </Stack>
        );
      }}
    </TradingPage>
  );
}
