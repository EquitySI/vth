import { useRef, useState } from "react";
import type { ErrorView } from "../../design/contract/common";
import type { TradingApi } from "../../design/contract/trading";
import { toErrorView } from "../shared/resource";
import { useBook } from "../trading-shared/useBook";
import { ORDER_PAGE, TradingOrdersView, orderKey, type OrderFilters } from "./TradingOrdersView";

// Orders reads the open orders and the first page of fills of each account (Spec 16 section 18.41). Cancel asks first, sends
// one `connectors cancel` for the order's client order id, and keeps the row with "The order was not cancelled" when it fails.

export interface TradingOrdersProps {
  api: TradingApi;
  now: () => string;
  navigate: (address: string) => void;
  filters: OrderFilters;
  onFilters: (filters: OrderFilters) => void;
}

const PARTS = { snapshot: false, orders: true, fills: true };

export function TradingOrders({ api, now, navigate, filters, onFilters }: TradingOrdersProps) {
  const book = useBook(api, now, PARTS);
  const [rows, setRows] = useState(ORDER_PAGE);
  const [asking, setAsking] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [failure, setFailure] = useState<ErrorView | null>(null);
  // A press is taken once, even when two land before the next render.
  const sending = useRef(false);
  const confirm = () => {
    const order = book.state.data?.orders.find((item) => orderKey(item) === asking);
    if (!order || sending.current) {
      return;
    }
    sending.current = true;
    setAsking(null);
    setFailure(null);
    setCancelling(orderKey(order));
    api.cancel(order.account, order.client_order_id).then(
      () => {
        sending.current = false;
        setCancelling(null);
        book.reread(order.account);
      },
      (error: unknown) => {
        sending.current = false;
        setFailure(toErrorView(error));
        setCancelling(null);
      },
    );
  };
  return (
    <TradingOrdersView
      state={book.state}
      filters={filters}
      rows={rows}
      asking={asking}
      cancelling={cancelling}
      failure={failure}
      onFilters={onFilters}
      onMore={() => setRows((shown) => shown + ORDER_PAGE)}
      onRetry={book.retry}
      onRetryAccount={book.reread}
      onAccounts={() => navigate("/live/accounts")}
      onOpenAccount={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key)}`)}
      onNewOrder={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key)}&ticket=1`)}
      onAskCancel={setAsking}
      onConfirmCancel={confirm}
    />
  );
}
