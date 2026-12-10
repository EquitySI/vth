import { useNavigate } from "react-router-dom";
import { announceHalted, tradingApi } from "../api/trading";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { TradingLive } from "../screens/trading-live/TradingLive";

const nowIso = (): string => new Date().toISOString();

/** Live (S-43, Spec 16 section 18.40, `/trading`): every account with its money, orders, positions, last order and Halt. */
export function Trading() {
  const navigate = useNavigate();
  const clock = useClock();
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <TradingLive api={tradingApi} now={nowIso} navigate={navigate} onHalted={announceHalted} />
    </NowProvider>
  );
}
