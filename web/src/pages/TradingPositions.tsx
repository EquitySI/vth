import { useNavigate } from "react-router-dom";
import { tradingApi } from "../api/trading";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { TradingPositions as PositionsScreen } from "../screens/trading-positions/TradingPositions";

const nowIso = (): string => new Date().toISOString();

/** Positions (S-45, Spec 16 section 18.42, `/trading/positions`): every account's positions, grouped by account. */
export function TradingPositions() {
  const navigate = useNavigate();
  const clock = useClock();
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <PositionsScreen api={tradingApi} now={nowIso} navigate={navigate} />
    </NowProvider>
  );
}
