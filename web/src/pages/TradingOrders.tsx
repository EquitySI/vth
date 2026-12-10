import { useNavigate } from "react-router-dom";
import { tradingApi } from "../api/trading";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { TradingOrders as OrdersScreen } from "../screens/trading-orders/TradingOrders";
import { NO_ORDER_FILTERS, type OrderFilters, type OrderStateFilter } from "../screens/trading-orders/TradingOrdersView";

const nowIso = (): string => new Date().toISOString();
const STATES: readonly OrderStateFilter[] = ["all", "open", "filled", "cancelled"];

/** Orders (S-44, Spec 16 section 18.41, `/trading/orders`): every account's open and past orders, with Cancel. The
 * account, the state and the symbol live in the address (section 13.2). */
export function TradingOrders() {
  const navigate = useNavigate();
  const clock = useClock();
  const [address, set] = useAddressState({ account: NO_ORDER_FILTERS.account, state: NO_ORDER_FILTERS.state as string, symbol: NO_ORDER_FILTERS.symbol });
  const filters: OrderFilters = {
    account: address.account,
    state: STATES.find((state) => state === address.state) ?? "all",
    symbol: address.symbol,
  };
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <OrdersScreen api={tradingApi} now={nowIso} navigate={navigate} filters={filters} onFilters={(next) => set(next, { replace: true })} />
    </NowProvider>
  );
}
