import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useReducer, useRef, useState } from "react";
import { ALERT_COUNTS_KEY, COUNTS_MS, alertsList, alertsRead } from "../../api/alerts";
import type { Alert, AlertsCounts } from "../../design/contract/alerts";
import { addressOf } from "../../screens/alerts/addresses";
import { seqOf } from "../../screens/alerts/alertsModel";
import { INITIAL_TOASTS, dismiss, nextStep, receive, recordStart, visible, type ToastModel } from "../../screens/workspace/toasts";
import { deliver } from "./notify";

// The notifications of new alerts (Spec 16 section 18.34). The shell reads the counts every 15 s; the first answer after
// a start only records `newest`, so an old alert never pops up. When a later `newest` arrives the unread alerts are read
// and each new one of severity warning or critical is notified once: a system notification in the desktop app, a toast
// in the browser; at most three at once, then "and N more". An info alert changes only the badge. The mark is this
// window's, in memory (screens/workspace/toasts.ts holds the rules).

type Action =
  | { type: "start"; counts: AlertsCounts }
  | { type: "received"; counts: AlertsCounts; unread: readonly Alert[] }
  | { type: "dismiss"; id: string };

function reduce(model: ToastModel, action: Action): ToastModel {
  switch (action.type) {
    case "start":
      return model.started ? model : recordStart(model, action.counts);
    case "received":
      return receive(model, action.counts, action.unread);
    case "dismiss":
      return dismiss(model, action.id);
  }
}

/** The alerts to notify: warning and critical, newer than the last one this window notified. */
const freshOf = (model: ToastModel, unread: readonly Alert[]): Alert[] => {
  const mark = model.notified === null ? 0 : seqOf(model.notified);
  return unread.filter((alert) => alert.severity !== "info" && seqOf(alert.id) > mark);
};

export interface AlertToasts {
  alerts: readonly Alert[];
  more: number;
  onOpen: (alert: Alert) => void;
  onDismiss: (id: string) => void;
}

/** The toasts of the browser, or nothing in the desktop app, which notifies through the system instead. `onNavigate` goes
 * to the address of an alert's link. */
export function useAlertNotifications(counts: AlertsCounts | null, onNavigate: (address: string) => void): AlertToasts {
  const qc = useQueryClient();
  const [model, dispatch] = useReducer(reduce, INITIAL_TOASTS);
  const asked = useRef<string | null>(null);
  // A list that did not come is asked for again at the next poll, even when the counts have not changed since.
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!counts) {
      return undefined;
    }
    const step = nextStep(model, counts);
    if (step === "record") {
      dispatch({ type: "start", counts });
      return undefined;
    }
    if (step !== "fetch" || asked.current === counts.newest) {
      return undefined;
    }
    asked.current = counts.newest;
    let cancelled = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    alertsList({ unread: true, limit: 20 }).then(
      (list) => {
        if (cancelled) {
          return;
        }
        const fresh = freshOf(model, list.items);
        const desktop = deliver(fresh, () => undefined);
        // The desktop's alerts are notified; only the browser keeps them as toasts.
        dispatch({ type: "received", counts, unread: desktop ? [] : list.items });
      },
      () => {
        asked.current = null;
        if (!cancelled) {
          retry = setTimeout(() => setAttempt((count) => count + 1), COUNTS_MS);
        }
      },
    );
    return () => {
      cancelled = true;
      clearTimeout(retry);
      asked.current = null;
    };
    // `model` is read for what was notified before this answer; the effect runs again when the answer changes it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [counts, model.started, model.notified, attempt]);

  const shown = visible(model);
  return {
    alerts: shown.alerts,
    more: shown.more,
    onOpen: (alert) => {
      // Opening a toast marks the alert read and opens what it is about; a refusal changes nothing here.
      void alertsRead(alert.id, false)
        .catch(() => undefined)
        .finally(() => void qc.invalidateQueries({ queryKey: ALERT_COUNTS_KEY }));
      dispatch({ type: "dismiss", id: alert.id });
      const address = addressOf(alert.link, "pc");
      if (address) {
        onNavigate(address);
      }
    },
    onDismiss: (id) => dispatch({ type: "dismiss", id }),
  };
}
