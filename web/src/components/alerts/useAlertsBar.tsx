import type { ReactNode } from "react";
import { useAlertCounts } from "../../api/alerts";
import { AlertsBell } from "./AlertsBell";
import { useAlertNotifications, type AlertToasts } from "./useAlertNotifications";

/** The alerts parts of the workspace (Spec 16 section 14.1 item 2): the bell for the top bar's place, and the toasts of
 * the browser for the shell's toast stack. Both read the counts the shell reads every 15 s. */
export function useAlertsBar(open: (address: string) => void): { bell: ReactNode; toasts: AlertToasts } {
  const state = useAlertCounts();
  const toasts = useAlertNotifications(state.counts, open);
  return { bell: <AlertsBell state={state} onOpen={open} />, toasts };
}
