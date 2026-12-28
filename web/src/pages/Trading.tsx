import { useNavigate } from "react-router-dom";
import { alertsList } from "../api/alerts";
import { readPaperCard } from "../api/home";
import { viewed } from "../api/settings";
import { announceHalted, tradingApi } from "../api/trading";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { LiveHome } from "../screens/live-home/LiveHome";
import { ALERTS_READ, liveAlertsOf, type LiveAlerts } from "../screens/live-home/liveHome";

const nowIso = (): string => new Date().toISOString();

/** `alerts list --limit 50`, the list the Alerts page reads: the unread are counted by severity here, as the PC gives no counts by severity. */
const readAlerts = (signal: AbortSignal): Promise<LiveAlerts> =>
  viewed(async () => {
    const list = await alertsList({ unread: false, limit: ALERTS_READ });
    signal.throwIfAborted();
    return liveAlertsOf(list);
  }, "alerts list");

const readPaper = () => viewed(readPaperCard, "paper status");

/** Live (`/live`): the Live summary (the strip, the cards, Needs attention and Halt; Spec 16 section 18.40). The web below
 * 1 024 px has Chat and Agents only, so this page is always the PC's. */
export function Trading() {
  const navigate = useNavigate();
  const clock = useClock();
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <LiveHome api={tradingApi} alerts={readAlerts} paper={readPaper} now={nowIso} navigate={navigate} onHalted={announceHalted} />
    </NowProvider>
  );
}
