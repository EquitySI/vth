import { notify as showSystemNotification, isDesktop } from "../../api/desktop";
import type { Alert } from "../../design/contract/alerts";
import { SEVERITY_WORD } from "../../screens/alerts/format";
import { MAX_TOASTS, moreLine } from "../../screens/workspace/toasts";

// How a new alert reaches the person (Spec 16 sections 12.4 and 18.34): a system notification in the desktop app, an
// in-page toast in the browser. The alert's words are the PC's; nothing here decides what an alert says.

/** The first alerts to show of those that arrived, newest first, and how many more there are. */
export function splitFresh(fresh: readonly Alert[]): { shown: Alert[]; more: number } {
  const ordered = [...fresh].sort((a, b) => Number(b.id.replace("al_", "")) - Number(a.id.replace("al_", "")));
  return { shown: ordered.slice(0, MAX_TOASTS), more: Math.max(0, ordered.length - MAX_TOASTS) };
}

/** The title and the body of an alert's system notification: the severity word and the subject, then the message. */
export function noticeOf(alert: Alert): { title: string; body: string } {
  return { title: `${SEVERITY_WORD[alert.severity]}: ${alert.subject}`, body: alert.message };
}

/** At most three system notifications, then one for the rest: "and 2 more". A refusal of the system is ignored: the
 * alert is still in the bell and on the Alerts page. */
export async function notifyDesktop(fresh: readonly Alert[], send: (title: string, body: string) => Promise<void> = showSystemNotification): Promise<void> {
  const { shown, more } = splitFresh(fresh);
  const line = moreLine(more);
  for (const alert of shown) {
    const { title, body } = noticeOf(alert);
    await send(title, body).catch(() => undefined);
  }
  if (line) {
    await send(line, "").catch(() => undefined);
  }
}

/** Gives the new alerts to the desktop's notifications, or to the toasts in a browser. Returns whether it was the desktop's. */
export function deliver(fresh: readonly Alert[], toast: (alerts: readonly Alert[]) => void): boolean {
  if (fresh.length === 0) {
    return isDesktop();
  }
  if (isDesktop()) {
    void notifyDesktop(fresh);
    return true;
  }
  toast(fresh);
  return false;
}
