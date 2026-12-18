import { useEffect, useEffectEvent, useReducer, useRef } from "react";
import type { AlertsApi } from "../../design/contract/alerts";
import { useDevice } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { addressOf, detailAddress } from "./addresses";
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
import { AlertsView } from "./AlertsView";

// S-37 as a container: loads the first page, keeps the pages already loaded when it refreshes (on open, every 30 s,
// and when the poll finds other counts), and keeps what is read, refused and replaced. A read is shown before the PC
// answers and put back if the PC refuses it. All the looks are in AlertsView.

export interface AlertsProps {
  api: AlertsApi;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  /** Go to an address of this app: "/research/runs/r_5a0b9c12", "/live/accounts?account=binance:main", or the detail pane. */
  onNavigate: (address: string) => void;
  /** The way back to Home (a phone). */
  onBack?: (() => void) | undefined;
  /** The filter of the address (`/alerts?filter=unread`): the list opens with it, and follows it when Back or Forward changes it. */
  initialFilter?: AlertFilter | undefined;
  /** The person chose a filter: the address follows (Spec 16 section 13.2). */
  onFilter?: ((filter: AlertFilter) => void) | undefined;
  /** The connection is not `connected`: the last list is shown quiet. */
  dimmed?: boolean | undefined;
}

/** The list reloads this often while the screen is open (Spec 30 section 14.9). */
export const REFRESH_MS = 30_000;

export function Alerts({ api, now, onNavigate, onBack, initialFilter, onFilter, dimmed }: AlertsProps) {
  const { platform } = useDevice();
  const [local, dispatch] = useReducer(alertsReducer, initialFilter, (filter) => initialLocal(filter));
  const latest = useRef<AlertsModel | null>(null);
  const resource = useResource<AlertsModel>(
    (signal) => api.list(queryOf(local.filter), signal).then((list) => mergeRefresh(latest.current, list, local.filter)),
    { now, isEmpty: (model) => model.total === 0, refreshMs: REFRESH_MS },
  );
  const { patch, refresh } = resource;
  useEffect(() => {
    latest.current = resource.state.data;
  });
  // The list a press is about. A press right after the first answer is drawn can come before the effect above ran.
  const listed = () => latest.current ?? resource.state.data;

  // The poll's answer: other counts than the list's mean a new alert, or alerts read on another device.
  const onCounts = useEffectEvent((counts: Parameters<Parameters<AlertsApi["subscribe"]>[0]>[0]) => {
    const model = latest.current;
    if (model && countsDiffer(model, counts)) {
      refresh();
    }
  });
  useEffect(() => api.subscribe((counts) => onCounts(counts)), [api]);

  /** Read one alert, or with `through` it and every older unread one. A single read is shown at once and put back
   * if the PC refuses it; Mark all read waits for the PC. */
  const read = async (id: string, through: boolean) => {
    const model = listed();
    if (!model) {
      return { status: "failed" as const, marked: 0, message: "The list is not loaded." };
    }
    const shown = markRead(model, id, through);
    if (!through && shown.marked.length === 0) {
      return { status: "ok" as const, marked: 0 };
    }
    const before = { unread: model.unread, worst: model.worst };
    if (!through) {
      // From the model as it is now: a selection made a moment ago in the same tap is not in `latest` yet.
      patch((current) => markRead(current, id, false).model);
    }
    try {
      const result = await api.read(id, { through });
      patch((current) => applyRead(through ? markRead(current, id, true).model : current, result));
      return { status: "ok" as const, marked: result.marked };
    } catch (error) {
      const view = toErrorView(error);
      if (view.code === "ALERT_NOT_FOUND") {
        // A newer alert of its kind replaced it: nothing to put back, the list is loaded again.
        refresh();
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

  // A tap or Open reads the alert and opens its link at once: the link opens even when the read is refused, and an
  // alert that was replaced still opens the object it was about.
  const open = (id: string) => {
    const alert = listed()?.items.find((candidate) => candidate.id === id);
    if (!alert) {
      return;
    }
    readOne(id);
    const address = addressOf(alert.link, platform);
    if (address) {
      onNavigate(address);
    }
  };

  // A tablet's tap or a PC's subject shows the detail and reads the alert; the PC shows it in the other pane.
  const select = (id: string) => {
    patch((model) => ({ ...model, selected: id }));
    readOne(id);
    if (platform === "pc") {
      onNavigate(detailAddress(id));
    }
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
    if (!next) {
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
    dispatch({ type: "filter", filter });
    refresh();
  };
  const choose = (filter: AlertFilter) => {
    changeFilter(filter);
    onFilter?.(filter);
  };
  // Back and Forward change the address under the list: the filter follows, and the list is read again.
  const follow = useEffectEvent((filter: AlertFilter) => {
    if (filter !== local.filter) {
      changeFilter(filter);
    }
  });
  useEffect(() => {
    if (initialFilter) {
      follow(initialFilter);
    }
  }, [initialFilter]);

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
      onFilter={choose}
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
