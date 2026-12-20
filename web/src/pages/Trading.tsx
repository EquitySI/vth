import { useNavigate } from "react-router-dom";
import { alertsList } from "../api/alerts";
import { viewed } from "../api/settings";
import { announceHalted, tradingApi } from "../api/trading";
import { UpdatingMark, useDevice } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { LiveHome } from "../screens/live-home/LiveHome";
import { ALERTS_READ, liveAlertsOf, type LiveAlerts } from "../screens/live-home/liveHome";
import { TradingLive } from "../screens/trading-live/TradingLive";

const nowIso = (): string => new Date().toISOString();

/** `alerts list --limit 50`, the list the Alerts page reads: the unread are counted by severity here, as the PC gives no counts by severity. */
const readAlerts = (signal: AbortSignal): Promise<LiveAlerts> =>
  viewed(async () => {
    const list = await alertsList({ unread: false, limit: ALERTS_READ });
    signal.throwIfAborted();
    return liveAlertsOf(list);
  }, "alerts list");

/** Live (`/live`): on the PC the Live summary (the strip, the cards, Needs attention and Halt); on the phone and the
 * tablet S-43, one card an account with Halt (Spec 16 section 18.40). */
export function Trading() {
  const navigate = useNavigate();
  const clock = useClock();
  const app = useDevice().platform === "app";
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      {app ? (
        <TradingLive api={tradingApi} now={nowIso} navigate={navigate} onHalted={announceHalted} />
      ) : (
        <LiveHome api={tradingApi} alerts={readAlerts} now={nowIso} navigate={navigate} onHalted={announceHalted} />
      )}
    </NowProvider>
  );
}
