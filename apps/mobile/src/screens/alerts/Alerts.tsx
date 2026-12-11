import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { AlertsCounts } from "../../api/types";
import type { AppRoute } from "../../features/alerts/links";
import { appRouteOf } from "../../features/alerts/links";
import { useActive } from "../overview/useActive";
import { nowIso, unpaired, useRefreshOnReturn } from "../runs/useResearch";
import { toErrorView, useResource } from "../shared/resource";
import { AlertsView } from "./AlertsView";
import type { AlertsApi } from "./alertsApi";
import { alertsReducer, initialLocal } from "./alertsLocal";
import {
  appendPage,
  applyRead,
  countsDiffer,
  markRead,
  mergeRefresh,
  newestShown,
  queryOf,
  restoreRead,
  type AlertFilter,
  type AlertsModel,
} from "./alertsModel";

// S-37 as a container: loads the first page, keeps the pages already loaded when it refreshes (on open, every 30 s while
// the tab is in front and the app is active, when the person comes back, and when the app's own count poll finds other
// counts), and keeps what is read, refused and replaced. The counts are the app's: this screen takes them from
// `useAlertCounts` and starts no poll of its own. A read is shown before the PC answers and put back if the PC refuses
// it. All the looks are in AlertsView.

export interface AlertsProps {
  /** Null while no PC is paired. */
  api: AlertsApi | null;
  /** The counts the app polls (`useAlertCounts`): other counts than the list's mean a new alert, or a read elsewhere. */
  counts: AlertsCounts | null;
  /** The app's counts are asked again after a read, so the bell and the badge follow. */
  onRead?: (() => void) | undefined;
  /** The connection is not `connected`: the last list is shown quiet. */
  dimmed?: boolean | undefined;
  /** Open the screen of an alert's link: a route of the link table (`appRouteOf`). */
  onOpenRoute: (route: AppRoute) => void;
  /** The way back to Home (a phone). */
  onBack?: (() => void) | undefined;
  /** The filter the list opens with. */
  initialFilter?: AlertFilter | undefined;
}

/** The list reloads this often while the screen is in front and the app is active (Spec 30 section 14.9). */
export const REFRESH_MS = 30_000;

export function Alerts({ api, counts, onRead, dimmed, onOpenRoute, onBack, initialFilter }: AlertsProps) {
  const active = useActive();
  const [local, dispatch] = useReducer(alertsReducer, initialFilter, (filter) => initialLocal(filter));
  const latest = useRef<AlertsModel | null>(null);
  const resource = useResource<AlertsModel>(
    (signal) => (api ? api.list(queryOf(local.filter), signal).then((list) => mergeRefresh(latest.current, list, local.filter)) : unpaired()),
    { now: nowIso, isEmpty: (model) => model.total === 0, ...(active ? { refreshMs: REFRESH_MS } : {}) },
  );
  const { patch, refresh } = resource;
  useRefreshOnReturn(active, refresh);
  useEffect(() => {
    latest.current = resource.state.data;
  });
  // The list a press is about. A press right after the first answer is drawn can come before the effect above ran.
  const listed = () => latest.current ?? resource.state.data;

  // The poll's answer: other counts than the list's mean a new alert, or alerts read on another device.
  const onCounts = useEffectEvent((next: AlertsCounts) => {
    const model = latest.current;
    if (model && countsDiffer(model, next)) {
      refresh();
    }
  });
  useEffect(() => {
    if (counts) {
      onCounts(counts);
    }
  }, [counts]);

  /** Read one alert, or with `through` it and every older unread one. A single read is shown at once and put back if the PC
   * refuses it; Mark all read waits for the PC. */
  const read = async (id: string, through: boolean) => {
    const model = listed();
    if (!model || !api) {
      return { status: "failed" as const, marked: 0, message: "The list is not loaded." };
    }
    const shown = markRead(model, id, through);
    if (!through && shown.marked.length === 0) {
      return { status: "ok" as const, marked: 0 };
    }
    const before = { unread: model.unread, worst: model.worst };
    if (!through) {
      patch((current) => markRead(current, id, false).model);
    }
    try {
      const result = await api.read(id, through);
      patch((current) => applyRead(through ? markRead(current, id, true).model : current, result));
      onRead?.();
      return { status: "ok" as const, marked: result.marked };
    } catch (error) {
      const view = toErrorView(error);
      if (view.code === "ALERT_NOT_FOUND") {
        // A newer alert of its kind replaced it: nothing to put back, the list is loaded again.
        refresh();
        onRead?.();
        return { status: "replaced" as const, marked: 0 };
      }
      if (!through) {
        patch((current) => restoreRead(current, shown.marked, before));
      }
      return { status: "failed" as const, marked: 0, message: view.message };
    }
  };

  const readOne = (id: string) => {
    dispatch({ type: "readStarted" });
    void read(id, false).then((result) => {
      if (result.status === "failed") {
        dispatch({ type: "readFailed", id, message: result.message });
      } else if (result.status === "replaced") {
        dispatch({ type: "replaced", id });
      }
    });
  };

  // A tap or Open reads the alert and opens its link at once: the link opens even when the read is refused, and an alert
  // that was replaced still opens the object it was about. A link the app has no route for opens nothing.
  const open = (id: string) => {
    const alert = listed()?.items.find((candidate) => candidate.id === id);
    if (!alert) {
      return;
    }
    readOne(id);
    const route = appRouteOf(alert.link);
    if (route) {
      onOpenRoute(route);
    }
  };

  // A tablet's tap shows the detail beside the list and reads the alert.
  const select = (id: string) => {
    patch((model) => ({ ...model, selected: id }));
    readOne(id);
  };

  const markAll = () => {
    const model = listed();
    const id = model ? newestShown(model) : null;
    if (!model || id === null) {
      return;
    }
    const count = model.unread;
    dispatch({ type: "markAllStarted" });
    void read(id, true).then((result) => {
      if (result.status === "failed") {
        dispatch({ type: "markAllFailed", message: result.message });
        return;
      }
      dispatch({ type: "markAllDone", cleared: result.marked || count });
      if (local.filter === "unread") {
        refresh();
      }
    });
  };

  const showMore = () => {
    const next = listed()?.next;
    if (!next || !api || local.loadingMore) {
      return;
    }
    dispatch({ type: "moreStarted" });
    api.list(queryOf(local.filter, next)).then(
      (page) => {
        patch((model) => appendPage(model, page));
        dispatch({ type: "moreDone" });
      },
      () => dispatch({ type: "moreFailed" }),
    );
  };

  const changeFilter = (filter: AlertFilter) => {
    if (filter === local.filter) {
      return;
    }
    dispatch({ type: "filter", filter });
    refresh();
  };

  return (
    <AlertsView
      state={resource.state}
      filter={local.filter}
      failed={local.failed}
      markingAll={local.markingAll}
      markAllFailed={local.markAllFailed}
      cleared={local.cleared}
      replaced={local.replaced}
      loadingMore={local.loadingMore}
      moreFailed={local.moreFailed}
      dimmed={dimmed === true}
      onBack={onBack}
      onFilter={changeFilter}
      onMarkAll={markAll}
      onPress={open}
      onOpen={open}
      onSelect={select}
      onMore={showMore}
      onRetry={resource.retry}
      onRetryRead={readOne}
    />
  );
}
