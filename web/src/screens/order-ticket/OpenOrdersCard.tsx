import type { ScreenState } from "../../design/contract/common";
import type { OpenOrder } from "../../design/contract/connectors";
import { Badge, Button, Card, Stack, Table, Text } from "../../design/primitives";
import { Block } from "../account-detail/Block";
import { filledOf, orderStatusWords } from "../account-detail/format";
import { formatClock, plural } from "../shared/format";
import { ORDER_ROWS, type Block as GateBlock, type Pending } from "./ticket";
import { sideWord, typeWord, withUnit } from "./format";

// The open orders of the account, each with its own Cancel. A halted account still cancels (it only lowers risk);
// an account with no session cannot be read at all.

export interface OpenOrdersCardProps {
  orders: ScreenState<OpenOrder[]>;
  block: GateBlock | null;
  rows: number;
  sending: Pending | null;
  quote: string | null;
  onAskCancel: (id: string) => void;
  onMore: () => void;
  onRetry: () => void;
}

function OrdersTable({ orders, rows, sending, quote, onAskCancel, onMore }: Omit<OpenOrdersCardProps, "orders" | "block" | "onRetry"> & { orders: OpenOrder[] }) {
  if (orders.length === 0) {
    return <Text tone="muted">No open orders. Nothing is waiting on the book.</Text>;
  }
  const shown = orders.slice(0, rows);
  return (
    <Stack gap={3}>
      <Table
        label="Open orders"
        dense
        rows={shown}
        rowKey={(order) => order.client_order_id}
        columns={[
          {
            key: "symbol",
            header: "Symbol",
            primary: true,
            cell: (order: OpenOrder) => (
              <Stack direction="row" gap={2} align="baseline" wrap>
                <Text weight="medium">{order.symbol}</Text>
                <Text size="sm" tone="muted">{sideWord(order.side)}</Text>
              </Stack>
            ),
          },
          { key: "type", header: "Type", cell: (order) => <Text size="sm">{typeWord(order.type)}</Text> },
          { key: "qty", header: "Filled of quantity", align: "end", cell: (order) => <Text variant="number">{filledOf(order)}</Text> },
          { key: "limit", header: "Limit price", align: "end", cell: (order) => <Text variant="number">{withUnit(order.limit_price, quote)}</Text> },
          {
            key: "status",
            header: "Status",
            cell: (order) => (
              <Stack direction="row">
                <Badge label={orderStatusWords(order.status)} tone={order.status === "NEW" ? "muted" : "info"} />
              </Stack>
            ),
          },
          { key: "order", header: "Client order id", cell: (order) => <Text variant="mono" tone="muted">{order.client_order_id}</Text> },
          { key: "updated", header: "Updated", optional: true, cell: (order) => <Text size="sm" tone="muted" nowrap>{formatClock(order.updated_at)}</Text> },
          {
            key: "cancel",
            header: "Action",
            cell: (order) => {
              const cancelling = sending?.kind === "cancel" && sending.id === order.client_order_id;
              return (
                <Stack direction="row">
                  <Button
                    variant="secondary"
                    size="sm"
                    label={cancelling ? "Cancelling..." : "Cancel"}
                    context={`${order.symbol} ${order.client_order_id}`}
                    busy={cancelling}
                    disabled={sending !== null}
                    popup="dialog"
                    onPress={() => onAskCancel(order.client_order_id)}
                  />
                </Stack>
              );
            },
          },
        ]}
      />
      {orders.length > shown.length ? (
        <Stack direction="row" gap={2} wrap>
          <Button variant="secondary" label={`Show ${ORDER_ROWS} more`} onPress={onMore} />
        </Stack>
      ) : null}
    </Stack>
  );
}

export function OpenOrdersCard(props: OpenOrdersCardProps) {
  const { orders, block, onRetry } = props;
  if (block === "no-session") {
    return (
      <Card title="Open orders">
        <Text tone="muted">The account has no session, so its open orders cannot be read. Sign in at the PC first.</Text>
      </Card>
    );
  }
  return (
    <Block
      title="Open orders"
      noun="the open orders"
      state={orders}
      shape="table"
      rows={3}
      onRetry={onRetry}
      actions={(list) => (list.length === 0 ? null : <Text size="sm" tone="muted">{plural(list.length, "open order")}</Text>)}
    >
      {(list) => (
        <Stack gap={3}>
          {block === "halted" ? <Text size="sm" tone="muted">The account is halted. Cancelling an open order still works: it only lowers risk.</Text> : null}
          <OrdersTable {...props} orders={list} />
        </Stack>
      )}
    </Block>
  );
}
