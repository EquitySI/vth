import { useNavigate } from "react-router-dom";
import { logsApi } from "../api/trading";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";
import { TradingLogs as LogsScreen } from "../screens/trading-logs/TradingLogs";
import { NO_LOG_FILTERS, type LogFilters } from "../screens/trading-logs/TradingLogsView";
import { LOG_KINDS } from "../screens/trading-logs/words";

const nowIso = (): string => new Date().toISOString();

/** Logs (S-46, Spec 16 section 18.43, `/trading/logs`): every account's orders and events, and who did each. It reads only.
 * The account and the kind live in the address (section 13.2); a kind that is not one of 18.43 reads as all kinds. */
export function TradingLogs() {
  const navigate = useNavigate();
  const clock = useClock();
  const [address, set] = useAddressState({ account: NO_LOG_FILTERS.account, kind: NO_LOG_FILTERS.kind as string });
  const filters: LogFilters = { account: address.account, kind: LOG_KINDS.find((kind) => kind === address.kind) ?? "" };
  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <LogsScreen api={logsApi} now={nowIso} navigate={navigate} filters={filters} onFilters={(next) => set(next, { replace: true })} />
    </NowProvider>
  );
}
