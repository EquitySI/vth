import type { Alert, AlertsCounts } from "../../design/contract/alerts";
import { seqOf } from "../alerts/alertsModel";

// The toasts of the PC (Spec 16 section 18.34): the shell reads the counts every 15 s; when `newest` is a later
// id than the last this window notified, the shell reads the unread alerts and notifies each new one of severity
// warning or critical. An info alert changes only the badge. The first answer after a start only records `newest`,
// so an old alert never pops up. At most three show at once, then one line "and N more". Every function is pure.

export const MAX_TOASTS = 3;

export interface ToastModel {
  /** The first answer has come. */
  started: boolean;
  /** The newest id this window has notified (or recorded at the start). */
  notified: string | null;
  /** The alerts with a toast, newest first. */
  shown: Alert[];
}

export const INITIAL_TOASTS: ToastModel = { started: false, notified: null, shown: [] };

/** What an answer of the poll asks for: the first only records, a later `newest` fetches the unread alerts. */
export function nextStep(model: ToastModel, counts: AlertsCounts): "record" | "fetch" | "none" {
  if (!model.started) {
    return "record";
  }
  const newest = counts.newest;
  if (newest === null) {
    return "none";
  }
  return model.notified === null || seqOf(newest) > seqOf(model.notified) ? "fetch" : "none";
}

/** The first answer: remember `newest`, show nothing. */
export function recordStart(model: ToastModel, counts: AlertsCounts): ToastModel {
  return { ...model, started: true, notified: counts.newest };
}

/** Warning and critical alerts newer than the last notified one get a toast; `newest` becomes the new mark. */
export function receive(model: ToastModel, counts: AlertsCounts, unread: readonly Alert[]): ToastModel {
  const mark = model.notified === null ? 0 : seqOf(model.notified);
  const fresh = unread.filter((alert) => alert.severity !== "info" && seqOf(alert.id) > mark).sort((a, b) => seqOf(b.id) - seqOf(a.id));
  const known = new Set(model.shown.map((alert) => alert.id));
  return { ...model, notified: counts.newest ?? model.notified, shown: [...fresh.filter((alert) => !known.has(alert.id)), ...model.shown] };
}

export function dismiss(model: ToastModel, id: string): ToastModel {
  return { ...model, shown: model.shown.filter((alert) => alert.id !== id) };
}

/** At most three toasts, and how many more there are. */
export function visible(model: ToastModel): { alerts: Alert[]; more: number } {
  return { alerts: model.shown.slice(0, MAX_TOASTS), more: Math.max(0, model.shown.length - MAX_TOASTS) };
}

/** "and 2 more", or null with none. */
export function moreLine(more: number): string | null {
  return more > 0 ? `and ${more} more` : null;
}
