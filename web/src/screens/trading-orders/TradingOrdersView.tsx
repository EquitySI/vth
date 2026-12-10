import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { TradingAccount, TradingOrder, TradingRows } from "../../design/contract/trading";
import { Badge, Button, DenseTable, Menu, Notice, SearchField, Segmented, Select, Stack, Text, Toolbar, type DenseColumn } from "../../design/primitives";
import { filledOf, orderStatusWords } from "../account-detail/format";
import { CancelDialog } from "../order-ticket/Confirm";
import { formatDateTime, plural } from "../shared/format";
import { TradingPage } from "../trading-shared/Page";
import { accountOptions, amount, sideWord } from "../trading-shared/words";

// Open and past orders of every account. Cancel as the account's order ticket does: an open order, after the
// question, on a halted account too (it only lowers risk).

export type OrderStateFilter = "all" | "open" | "filled" | "cancelled";

export interface OrderFilters {
  account: string;
  state: OrderStateFilter;
  symbol: string;
}

export const NO_ORDER_FILTERS: OrderFilters = { account: "", state: "all", symbol: "" };
export const ORDER_PAGE = 100;

/** An order is told by its account and its client order id: two accounts may use the same id. */
export const orderKey = (order: Pick<TradingOrder, "account" | "client_order_id">): string => `${order.account}/${order.client_order_id}`;

export function filterOrders(orders: readonly TradingOrder[], { account, state, symbol }: OrderFilters): TradingOrder[] {
  const text = symbol.trim().toUpperCase();
  return orders.filter(
    (order) =>
      (account === "" || order.account === account) &&
      (state === "all" || (state === "open" ? order.open : order.status === (state === "filled" ? "FILLED" : "CANCELED"))) &&
      order.symbol.toUpperCase().includes(text),
  );
}

export interface TradingOrdersViewProps {
  state: ScreenState<TradingRows>;
  filters: OrderFilters;
  rows: number;
  /** The order the dialog asks about, by `orderKey`. */
  asking: string | null;
  cancelling: string | null;
  failure: ErrorView | null;
  onFilters: (filters: OrderFilters) => void;
  onMore: () => void;
  onRetry: () => void;
  onAccounts: () => void;
  onOpenAccount: (key: string) => void;
  onNewOrder: (key: string) => void;
  onRetryAccount: (key: string) => void;
  onAskCancel: (id: string | null) => void;
  onConfirmCancel: () => void;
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
  const columns: DenseColumn<TradingOrder>[] = [
    { key: "symbol", header: "Symbol", primary: true, clip: true, full: (o) => o.symbol, cell: (o) => o.symbol },
    { key: "account", header: "Account", clip: true, full: (o) => o.account, cell: (o) => o.account },
    { key: "side", header: "Side", cell: (o) => sideWord(o.side) },
    { key: "qty", header: "Filled of quantity", align: "end", cell: (o) => <Text variant="number">{filledOf(o)}</Text> },
    { key: "price", header: "Price", align: "end", cell: (o) => <Text variant="number">{amount(o.price)}</Text> },
    { key: "state", header: "State", cell: (o) => <Badge label={orderStatusWords(o.status)} tone={o.open ? "info" : "muted"} /> },
    { key: "updated", header: "Updated (UTC)", drop: 2, cell: (o) => <Text size="sm" tone="muted">{formatDateTime(o.updated_at)}</Text> },
    { key: "id", header: "Client order id", drop: 1, clip: true, full: (o) => o.client_order_id, cell: (o) => <Text variant="mono" tone="muted">{o.client_order_id}</Text> },
    {
      key: "cancel",
      header: "Action",
      control: true,
      cell: (o) =>
        o.open ? (
          <Stack direction="row">
            <Button
              variant="secondary"
              size="sm"
              label={props.cancelling === orderKey(o) ? "Cancelling..." : "Cancel"}
              context={`${o.symbol} ${o.client_order_id}`}
              busy={props.cancelling === orderKey(o)}
              disabled={props.cancelling !== null}
              popup="dialog"
              onPress={() => props.onAskCancel(orderKey(o))}
            />
          </Stack>
        ) : null,
    },
  ];
  return (
    <TradingPage title="Orders" state={state} onRetry={props.onRetry} onAccounts={props.onAccounts} action={newOrder}>
      {(book) => {
        const matching = filterOrders(book.orders, filters);
        const open = matching.filter((order) => order.open).length;
        return (
          <Stack gap={3}>
            {props.failure ? <Notice tone="danger" title="The order was not cancelled">{props.failure.message}</Notice> : null}
            <Unread accounts={book.accounts} onRetryAccount={props.onRetryAccount} />
            <Toolbar
              label="Filters"
              start={
                <>
                  <Select inline label="Account" value={filters.account} options={accountOptions(book.accounts)} onChange={(value) => onFilters({ ...filters, account: value })} />
                  <Segmented
                    label="State"
                    value={filters.state}
                    options={[
                      { value: "all", label: "All" },
                      { value: "open", label: "Open" },
                      { value: "filled", label: "Filled" },
                      { value: "cancelled", label: "Canceled" },
                    ]}
                    onChange={(value) => onFilters({ ...filters, state: value as OrderStateFilter })}
                  />
                  <SearchField label="Symbol" value={filters.symbol} onChange={(symbol) => onFilters({ ...filters, symbol })} />
                </>
              }
              end={<Text size="sm" tone="muted">{`${plural(matching.length, "order")}, ${open} open`}</Text>}
            />
            {matching.length === 0 ? (
              <Stack direction="row" gap={2} align="center" wrap>
                <Text tone="muted">{book.orders.length === 0 ? "No orders yet." : "No order matches."}</Text>
                {book.orders.length > 0 ? <Button variant="link" label="Clear filters" onPress={() => onFilters(NO_ORDER_FILTERS)} /> : null}
              </Stack>
            ) : (
              <DenseTable
                label="Orders"
                columns={columns}
                rows={matching.slice(0, props.rows)}
                rowKey={orderKey}
                onOpen={(o) => props.onOpenAccount(o.account)}
                openLabel={(o) => `Open ${o.account}`}
              />
            )}
            {matching.length > props.rows ? (
              <Stack direction="row">
                <Button variant="secondary" label={`Show ${ORDER_PAGE} more`} onPress={props.onMore} />
              </Stack>
            ) : null}
            {asked && account ? (
              <CancelDialog account={account} order={{ ...asked, venue_order_id: null }} quote={account.currency} onDismiss={() => props.onAskCancel(null)} onConfirm={props.onConfirmCancel} />
            ) : null}
          </Stack>
        );
      }}
    </TradingPage>
  );
}
