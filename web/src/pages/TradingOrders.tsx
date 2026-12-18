import { useNavigate } from "react-router-dom";
import { tradingApi } from "../api/trading";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { TradingOrders as OrdersScreen } from "../screens/trading-orders/TradingOrders";
import { NO_ORDER_FILTERS, ORDER_STATES, ORDER_TYPES, sortOf, type OrderFilters } from "../screens/trading-orders/model";

const nowIso = (): string => new Date().toISOString();

/** Orders (S-44, Spec 16 section 18.41, `/trading/orders`): every account's open and past orders, with Cancel. The
 * account, the state, the type, the search and the sort live in the address (section 13.2). */
export function TradingOrders() {
  const navigate = useNavigate();
  const clock = useClock();
  const [address, set] = useAddressState({ ...NO_ORDER_FILTERS, state: NO_ORDER_FILTERS.state as string });
  const filters: OrderFilters = {
    account: address.account,
    state: ORDER_STATES.find((state) => state === address.state) ?? "all",
    symbol: address.symbol,
    type: ORDER_TYPES.find((type) => type === address.type) ?? "",
    sort: sortOf(address.sort),
  };
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <OrdersScreen api={tradingApi} now={nowIso} navigate={navigate} filters={filters} onFilters={(next) => set(next, { replace: true })} />
    </NowProvider>
  );
}
