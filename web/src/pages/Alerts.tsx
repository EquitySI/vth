import { useQuery } from "@tanstack/react-query";
import { useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { useAlertCounts, useAlertsApi } from "../api/alerts";
import { readVersion } from "../api/shell";
import { useAddressState } from "../components/workspace/useAddressState";
import { SideBySide, UpdatingMark } from "../design/primitives";
import { AlertDetailPane } from "../screens/alerts/AlertDetailPane";
import { Alerts as AlertsScreen } from "../screens/alerts/Alerts";
import { type AlertFilter } from "../screens/alerts/alertsModel";
import { NowProvider } from "../screens/shared/clock";
import { useClock } from "../screens/schedules/useClock";

const nowIso = (): string => new Date().toISOString();
const DETAIL = "/alerts?alert=";

/** Alerts (S-37, Spec 16 section 18.34, `/alerts`): the design's list over `alerts list` and `alerts read`, with the
 * selected alert's detail beside it. The filter and the selected alert live in the address (section 13.2). */
export function Alerts() {
  const navigate = useNavigate();
  const clock = useClock();
  const counts = useAlertCounts();
  const api = useAlertsApi(counts.counts);
  // The shell asks the server how it is every 15 s; this only looks at the answer: while it does not come, the last list
  // is shown quiet and nothing is marked read.
  const down = useQuery({ queryKey: ["health"], queryFn: readVersion, enabled: false }).isError;
  const [address, set] = useAddressState({ filter: "all", alert: "" });
  const filter: AlertFilter = address.filter === "unread" ? "unread" : "all";

  // The list asks for the other pane as `/alerts?alert=<id>`; every other address is a screen of its own.
  const go = useCallback(
    (to: string) => {
      if (to.startsWith(DETAIL)) {
        set({ alert: decodeURIComponent(to.slice(DETAIL.length)) }, { replace: true });
      } else {
        navigate(to);
      }
    },
    [navigate, set],
  );

  return (
    <NowProvider now={clock}>
      <UpdatingMark />
      <SideBySide
        first={
          <AlertsScreen
            api={api}
            now={nowIso}
            onNavigate={go}
            initialFilter={filter}
            dimmed={down}
            onFilter={(next) => set({ filter: next, alert: "" })}
          />
        }
        second={address.alert ? <AlertDetailPane key={address.alert} api={api} now={nowIso} id={address.alert} onNavigate={go} /> : undefined}
      />
    </NowProvider>
  );
}
