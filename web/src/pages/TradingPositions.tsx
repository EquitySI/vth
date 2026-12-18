import { useNavigate } from "react-router-dom";
import { tradingApi } from "../api/trading";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { NO_POSITION_FILTERS, sortOf, type PositionFilters } from "../screens/trading-positions/model";
import { TradingPositions as PositionsScreen } from "../screens/trading-positions/TradingPositions";

const nowIso = (): string => new Date().toISOString();

/** Positions (S-45, Spec 16 section 18.42, `/trading/positions?by=account|symbol`): every account's positions, grouped by
 * account or summed by symbol. The grouping, the account, the side, the search and the sort live in the address. */
export function TradingPositions() {
  const navigate = useNavigate();
  const clock = useClock();
  const [address, set] = useAddressState({ ...NO_POSITION_FILTERS, by: NO_POSITION_FILTERS.by as string });
  const filters: PositionFilters = {
    by: address.by === "symbol" ? "symbol" : "account",
    account: address.account,
    symbol: address.symbol,
    side: address.side === "long" || address.side === "short" ? address.side : "",
    sort: sortOf(address.sort),
  };
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <PositionsScreen api={tradingApi} now={nowIso} navigate={navigate} filters={filters} onFilters={(next) => set(next, { replace: true })} />
    </NowProvider>
  );
}
