import type { Alert, AlertsCounts, AlertsList, AlertsQuery, AlertsReadResult, Severity } from "../../design/contract/alerts";

// The model of the Alerts screen (Spec 16 section 18.34 `AlertsView`): the page of alerts that is open, with the
// counts of the PC, and the changes that happen while it is open: a read that is shown before the PC confirms it,
// a refresh that keeps the pages already loaded, the counts the poll brings. Every function is pure.

/** The page size of Spec 30 section 14.6. */
export const PAGE_SIZE = 50;

export type AlertFilter = "all" | "unread";

export interface AlertsModel {
  filter: AlertFilter;
  /** Unread alerts in the home, whatever the filter. */
  unread: number;
  /** Alerts that match the filter. */
  total: number;
  worst: Severity | null;
  /** The newest id of the PC, read or not: the poll compares it to find new alerts. */
  newest: string | null;
  /** Newest first. */
  items: Alert[];
  /** The `before` of the next page, or null on the last. */
  next: string | null;
  /** The alert in the detail (tablet, or the other pane on the PC). Null: the tablet shows the first. */
  selected: string | null;
  /** The alerts that arrived while the list was open: marked New. */
  fresh: string[];
}

const RANK: Record<Severity, number> = { info: 0, warning: 1, critical: 2 };

/** The number of `al_1047`: the ids rise with each alert and are never reused, so it orders them. */
export function seqOf(id: string): number {
  return Number(id.replace("al_", ""));
}

export function queryOf(filter: AlertFilter, before?: string | null): AlertsQuery {
  return { unread: filter === "unread", limit: PAGE_SIZE, ...(before ? { before } : {}) };
}

export function modelOf(list: AlertsList, filter: AlertFilter, selected: string | null = null): AlertsModel {
  return {
    filter,
    unread: list.unread,
    total: list.total,
    worst: list.worst,
    newest: list.newest,
    items: list.items,
    next: list.next,
    selected,
    fresh: [],
  };
}

/** The highest severity among the unread alerts of a list, or null. */
export function worstOf(alerts: readonly Alert[]): Severity | null {
  return alerts.reduce<Severity | null>((top, alert) => (alert.read || (top !== null && RANK[alert.severity] <= RANK[top]) ? top : alert.severity), null);
}

/** The next page joins the end of the list. The counts follow the PC; `newest` stays the head's, so a poll that
 * finds a newer alert still finds it. */
export function appendPage(model: AlertsModel, page: AlertsList): AlertsModel {
  const known = new Set(model.items.map((alert) => alert.id));
  return {
    ...model,
    items: [...model.items, ...page.items.filter((alert) => !known.has(alert.id))],
    next: page.next,
    unread: page.unread,
    total: page.total,
    worst: page.worst,
  };
}

/** A refresh brings the first page again: it replaces the head and keeps the older pages already loaded, so a
 * refresh every 30 s never takes the person back to the top. Alerts newer than the head before it are New. */
export function mergeRefresh(model: AlertsModel | null, list: AlertsList, filter: AlertFilter): AlertsModel {
  if (!model || model.filter !== filter) {
    return modelOf(list, filter);
  }
  const head = list.items;
  const last = head[head.length - 1];
  const older = last ? model.items.filter((alert) => seqOf(alert.id) < seqOf(last.id)) : [];
  const items = [...head, ...older];
  const top = model.items[0];
  const arrived = head.filter((alert) => top !== undefined && seqOf(alert.id) > seqOf(top.id)).map((alert) => alert.id);
  const present = new Set(items.map((alert) => alert.id));
  return {
    ...modelOf(list, filter, model.selected !== null && present.has(model.selected) ? model.selected : null),
    items,
    next: older.length > 0 ? model.next : list.next,
    fresh: [...new Set([...model.fresh, ...arrived])].filter((id) => present.has(id)),
  };
}

/** What a read changes before the PC answers (Spec 30 section 14.9): the alert, or with `through` that alert and
 * every older unread one, turns read, and the counts drop. `marked` is empty when nothing was unread. */
export function markRead(model: AlertsModel, id: string, through: boolean): { model: AlertsModel; marked: string[] } {
  const limit = seqOf(id);
  const marked = model.items.filter((alert) => !alert.read && (through ? seqOf(alert.id) <= limit : alert.id === id)).map((alert) => alert.id);
  if (marked.length === 0) {
    return { model, marked };
  }
  const hit = new Set(marked);
  const items = model.items.map((alert) => (hit.has(alert.id) ? { ...alert, read: true, read_at: alert.read_at ?? alert.time } : alert));
  const unread = through
    ? items.filter((alert) => seqOf(alert.id) > limit && !alert.read).length
    : Math.max(0, model.unread - marked.length);
  const worst = unread === 0 ? null : (worstOf(items) ?? model.worst);
  return { model: { ...model, items, unread, worst }, marked };
}

/** The PC refused the read: the rows are unread again and the counts are the ones before. */
export function restoreRead(model: AlertsModel, ids: readonly string[], before: Pick<AlertsModel, "unread" | "worst">): AlertsModel {
  const hit = new Set(ids);
  return {
    ...model,
    items: model.items.map((alert) => (hit.has(alert.id) ? { ...alert, read: false, read_at: null } : alert)),
    unread: before.unread,
    worst: before.worst,
  };
}

/** The PC answered a read: its counts are the truth. */
export function applyRead(model: AlertsModel, result: AlertsReadResult): AlertsModel {
  return { ...model, unread: result.unread, worst: result.worst };
}

/** The poll answered with counts that differ from the list's: a new alert, or alerts read on another device. The
 * list is loaded again. The poll's own count after a read of this screen equals the list's, so it never reloads. */
export function countsDiffer(model: AlertsModel, counts: AlertsCounts): boolean {
  return counts.newest !== model.newest || counts.unread !== model.unread || counts.worst !== model.worst;
}

/** Mark all read sends the newest id shown, so an alert that came after the list loaded stays unread. */
export function newestShown(model: AlertsModel): string | null {
  return model.items[0]?.id ?? null;
}

/** The alert the detail shows: the selected one, else the first (the tablet opens on the newest). */
export function detailOf(model: AlertsModel): Alert | null {
  return model.items.find((alert) => alert.id === model.selected) ?? model.items[0] ?? null;
}

/** "Showing 50 of 240". */
export function shownLine(model: AlertsModel): string {
  return `Showing ${model.items.length} of ${model.total}`;
}
