/**
 * The Alerts screen (Spec 30 sections 14.9 and 14.10, Spec 16 section 18.34): All and Unread, Mark
 * all read, newest first, pages of 50 with the next page at the end of the list (`--before`), pull
 * to refresh, and a refresh on focus and every 30 s while focused and the app is active.
 *
 * A tap marks the alert read (`alerts read <id>`) and opens its screen; a link the app has no route
 * for says "Open this on the PC". From 700 points the screen is a list and a detail. The list
 * lives in this screen's memory and is never written to the phone's storage.
 *
 * The model and the local state are the design's reducers (`alertsModel.ts`, `alertsLocal.ts`).
 */
import React, { useCallback, useEffect, useReducer, useRef, useState } from "react";
import {
  FlatList,
  RefreshControl,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter } from "expo-router";
import { CommandError } from "../../api/errors";
import type { Alert } from "../../api/types";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { Loading } from "../../components/Loading";
import { useConnection } from "../../connection/provider";
import { useI18n } from "../../i18n";
import { useTheme } from "../../theme/ThemeProvider";
import { usePollChain } from "../paper/polling";
import { AlertDetail } from "./AlertDetail";
import { useAlertCounts } from "./AlertCountsProvider";
import { AlertRow } from "./AlertRow";
import { isAlertNotFound, isForbidden, listAlerts, readAlerts } from "./api";
import { alertsReducer, initialLocal } from "./alertsLocal";
import {
  PAGE_SIZE,
  appendPage,
  applyRead,
  countsDiffer,
  detailOf,
  markRead,
  mergeRefresh,
  newestShown,
  queryOf,
  restoreRead,
  type AlertFilter,
  type AlertsModel,
} from "./alertsModel";
import { appRouteOf } from "./links";

/** The list reloads this often while the screen is focused and the app is active (Spec 30 section 14.9). */
export const LIST_POLL_MS = 30_000;
/** From this width the screen is a list and a detail (Spec 16 section 15). */
export const TABLET_MIN_WIDTH = 700;

const UNREACHABLE = new Set(["reconnecting", "unreachable", "offline"]);

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

/** The CLI's message and problems verbatim for a command that ran and failed; the message otherwise. */
function viewOf(error: unknown): { message: string; problems: string[] } {
  if (error instanceof CommandError) {
    return { message: error.message, problems: error.problems };
  }
  return { message: error instanceof Error ? error.message : "Request failed", problems: [] };
}

type ReadOutcome =
  | { status: "ok"; marked: number }
  | { status: "replaced"; marked: 0 }
  | { status: "failed"; marked: 0; message: string };

export function AlertsScreen() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const router = useRouter();
  const connection = useSafeConnection();
  const transport = connection?.transport ?? null;
  const connected = connection?.state === "connected";
  const dimmed = UNREACHABLE.has(connection?.state ?? "");
  const { counts, refresh: refreshCounts } = useAlertCounts();
  const { width } = useWindowDimensions();
  const tablet = width >= TABLET_MIN_WIDTH;

  const [local, dispatch] = useReducer(alertsReducer, undefined, () => initialLocal("all"));
  const [model, setModel] = useState<AlertsModel | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [forbidden, setForbidden] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const modelRef = useRef<AlertsModel | null>(null);
  const filterRef = useRef<AlertFilter>("all");
  const loadSeq = useRef(0);

  /** Every change of the list goes through here, so a press always reads the list as it is now. */
  const apply = useCallback((next: AlertsModel | null) => {
    modelRef.current = next;
    setModel(next);
  }, []);

  const load = useCallback(async () => {
    if (!transport || forbidden) {
      return;
    }
    const filter = filterRef.current;
    const mine = ++loadSeq.current;
    try {
      const list = await listAlerts(transport, queryOf(filter));
      if (mine !== loadSeq.current) {
        return;
      }
      apply(mergeRefresh(modelRef.current, list, filter));
      setLoadError(null);
    } catch (error) {
      if (mine !== loadSeq.current) {
        return;
      }
      if (isForbidden(error)) {
        setForbidden(true);
        return;
      }
      // A list already on screen stays: the notice carries the failure.
      setLoadError(error);
    }
  }, [transport, forbidden, apply]);

  // On open and on focus, then every 30 s while focused and the app is active.
  usePollChain(load, LIST_POLL_MS, transport !== null && connected && !forbidden);

  // The app shell's poll found other counts than the list shows: a new alert, or reads elsewhere.
  useEffect(() => {
    const shown = modelRef.current;
    if (shown && counts && countsDiffer(shown, counts)) {
      void load();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [counts]);

  /** Read one alert, or with `through` it and every older unread one. One alert shows read at once and is
   * put back if the PC refuses; Mark all read waits for the PC. */
  const read = async (id: string, through: boolean): Promise<ReadOutcome> => {
    const shown = modelRef.current;
    if (!shown || !transport) {
      return { status: "failed", marked: 0, message: t.alerts.loading };
    }
    const change = markRead(shown, id, through);
    if (!through && change.marked.length === 0) {
      return { status: "ok", marked: 0 };
    }
    const before = { unread: shown.unread, worst: shown.worst };
    if (!through) {
      apply(change.model);
    }
    try {
      const result = await readAlerts(transport, id, through);
      const current = modelRef.current;
      if (current) {
        apply(applyRead(through ? markRead(current, id, true).model : current, result));
      }
      void refreshCounts();
      return { status: "ok", marked: result.marked };
    } catch (error) {
      if (isAlertNotFound(error)) {
        // A newer alert of its kind replaced it: nothing to put back, the list is loaded again.
        void load();
        void refreshCounts();
        return { status: "replaced", marked: 0 };
      }
      const current = modelRef.current;
      if (!through && current) {
        apply(restoreRead(current, change.marked, before));
      }
      return { status: "failed", marked: 0, message: viewOf(error).message };
    }
  };

  const readOne = (id: string) => {
    dispatch({ type: "readStarted" });
    void read(id, false).then((outcome) => {
      if (outcome.status === "failed") {
        dispatch({ type: "readFailed", id, message: outcome.message });
      } else if (outcome.status === "replaced") {
        dispatch({ type: "replaced", id });
      }
    });
  };

  const alertOf = (id: string): Alert | undefined => modelRef.current?.items.find((item) => item.id === id);

  /** A tap or Open reads the alert and opens its screen at once: the link opens even when the read is
   * refused, and an alert that was replaced still opens the object it was about. */
  const open = (id: string) => {
    const alert = alertOf(id);
    if (!alert) {
      return;
    }
    readOne(id);
    const route = appRouteOf(alert.link);
    if (route) {
      router.push(route as never);
    }
  };

  /** A tablet's tap shows the detail beside the list and reads the alert. */
  const select = (id: string) => {
    const current = modelRef.current;
    if (current) {
      apply({ ...current, selected: id });
    }
    readOne(id);
  };

  const markAll = () => {
    const current = modelRef.current;
    const id = current ? newestShown(current) : null;
    if (!current || id === null) {
      return;
    }
    const count = current.unread;
    dispatch({ type: "markAllStarted" });
    void read(id, true).then((outcome) => {
      if (outcome.status === "failed") {
        dispatch({ type: "markAllFailed", message: outcome.message });
        return;
      }
      dispatch({ type: "markAllDone", cleared: outcome.marked || count });
      if (filterRef.current === "unread") {
        void load();
      }
    });
  };

  const showMore = () => {
    const next = modelRef.current?.next;
    if (!next || !transport || local.loadingMore) {
      return;
    }
    const filter = filterRef.current;
    dispatch({ type: "moreStarted" });
    listAlerts(transport, queryOf(filter, next)).then(
      (page) => {
        const current = modelRef.current;
        if (current && filterRef.current === filter) {
          apply(appendPage(current, page));
        }
        dispatch({ type: "moreDone" });
      },
      () => dispatch({ type: "moreFailed" })
    );
  };

  const changeFilter = (filter: AlertFilter) => {
    if (filter === filterRef.current) {
      return;
    }
    filterRef.current = filter;
    dispatch({ type: "filter", filter });
    void load();
  };

  const refresh = async () => {
    setRefreshing(true);
    await Promise.all([load(), refreshCounts()]);
    setRefreshing(false);
  };

  const retry = () => {
    setLoadError(null);
    void load();
  };

  // ---- the states ----

  if (forbidden) {
    return (
      <View testID="alerts-screen" style={[styles.center, { backgroundColor: colors.background }]}>
        <EmptyState testID="alerts-forbidden" title={t.alerts.forbidden} />
      </View>
    );
  }

  if (!model) {
    if (loadError) {
      const view = viewOf(loadError);
      return (
        <View testID="alerts-screen" style={[styles.center, { backgroundColor: colors.background }]}>
          <ErrorState testID="alerts-error" message={view.message} problems={view.problems} onRetry={retry} />
        </View>
      );
    }
    if (dimmed) {
      return (
        <View testID="alerts-screen" style={[styles.center, { backgroundColor: colors.background }]}>
          <ErrorState
            testID="alerts-offline"
            message={t.alerts.noConnection}
            onRetry={() => void connection?.retry()}
          />
        </View>
      );
    }
    return (
      <View testID="alerts-screen" style={[styles.center, { backgroundColor: colors.background }]}>
        <Loading title={t.alerts.loading} />
      </View>
    );
  }

  const unreadOnly = local.filter === "unread";
  const selectedId = tablet ? (detailOf(model)?.id ?? null) : null;
  const added = model.fresh.length;
  const remaining = model.total - model.items.length;
  const detail = tablet ? detailOf(model) : null;

  const header = (
    <View>
      <View style={[styles.toolbar, { marginBottom: spacing.sm }]}>
        <Text
          testID="alerts-count"
          style={[typography.caption, { color: colors.textSecondary, flex: 1, marginRight: spacing.sm }]}
        >
          {t.alerts.countLine(model.unread, model.total, unreadOnly)}
        </Text>
        {model.unread > 0 ? (
          <Button
            testID="alerts-mark-all"
            title={local.markingAll ? t.alerts.markingAll : t.alerts.markAllRead}
            variant="outline"
            loading={local.markingAll}
            disabled={local.markingAll || dimmed}
            onPress={markAll}
            style={styles.markAll}
          />
        ) : null}
      </View>
      {loadError && !dimmed ? (
        <Notice>
          <Banner
            testID="alerts-refresh-failed"
            type="warning"
            message={t.alerts.refreshFailed(viewOf(loadError).message)}
            onAction={retry}
          />
        </Notice>
      ) : null}
      {local.markAllFailed ? (
        <Notice>
          <Banner
            testID="alerts-mark-all-failed"
            type="warning"
            message={t.alerts.markAllFailed(local.markAllFailed)}
            actionLabel={t.alerts.tryAgain}
            onAction={markAll}
          />
        </Notice>
      ) : null}
      {local.failed ? (
        <Notice>
          <Banner
            testID="alerts-read-failed"
            type="warning"
            message={t.alerts.readFailed(local.failed.id, local.failed.message)}
            actionLabel={t.alerts.tryAgain}
            onAction={() => readOne(local.failed?.id ?? "")}
          />
        </Notice>
      ) : null}
      {local.replaced ? (
        <Notice>
          <Banner
            testID="alerts-replaced"
            type="info"
            message={`${t.alerts.replaced(local.replaced)}. ${t.alerts.replacedBody}`}
          />
        </Notice>
      ) : null}
      {added > 0 ? (
        <Notice>
          <Banner testID="alerts-new" type="info" message={t.alerts.newSinceOpen(added)} />
        </Notice>
      ) : null}
      <View style={[styles.filters, { marginBottom: spacing.sm }]}>
        <Filter id="all" label={t.alerts.filterAll} selected={!unreadOnly} onPress={() => changeFilter("all")} />
        <Filter id="unread" label={t.alerts.filterUnread} selected={unreadOnly} onPress={() => changeFilter("unread")} />
      </View>
      {local.cleared !== null ? (
        <Text
          accessibilityLiveRegion="polite"
          style={[typography.caption, { color: colors.textSecondary, marginBottom: spacing.sm }]}
        >
          {t.alerts.cleared(local.cleared)}
        </Text>
      ) : null}
    </View>
  );

  const footer = (
    <View style={[styles.footer, { paddingVertical: spacing.md }]}>
      <Text style={[typography.caption, { color: colors.textSecondary }]}>
        {t.alerts.shownLine(model.items.length, model.total)}
      </Text>
      {local.moreFailed ? (
        <Text style={[typography.caption, { color: colors.danger, marginTop: spacing.xs }]}>
          {t.alerts.moreFailed}
        </Text>
      ) : null}
      {model.next !== null ? (
        <Button
          testID="alerts-more"
          title={t.alerts.showMore(Math.min(PAGE_SIZE, Math.max(1, remaining)))}
          variant="outline"
          loading={local.loadingMore}
          onPress={showMore}
          style={{ marginTop: spacing.sm }}
        />
      ) : null}
    </View>
  );

  const list = (
    <FlatList
      testID="alerts-list"
      data={model.items}
      keyExtractor={(alert) => alert.id}
      extraData={[model.fresh, selectedId, dimmed, tablet]}
      contentContainerStyle={{ padding: spacing.md, flexGrow: 1 }}
      ListHeaderComponent={header}
      ListEmptyComponent={
        <View testID="alerts-empty">
          {unreadOnly ? (
            <EmptyState title={t.alerts.emptyUnread} />
          ) : (
            <EmptyState title={t.alerts.emptyTitle} description={t.alerts.emptyDescription} />
          )}
        </View>
      }
      ListFooterComponent={model.total > 0 ? footer : undefined}
      refreshControl={
        <RefreshControl
          testID="alerts-refresh"
          refreshing={refreshing}
          onRefresh={refresh}
          tintColor={colors.primary}
        />
      }
      onEndReachedThreshold={0.5}
      onEndReached={() => {
        if (model.next !== null && !local.loadingMore && !local.moreFailed) {
          showMore();
        }
      }}
      renderItem={({ item }) => (
        <AlertRow
          alert={item}
          fresh={model.fresh.includes(item.id)}
          selected={tablet && selectedId === item.id}
          dimmed={dimmed}
          tablet={tablet}
          onPress={tablet ? select : open}
        />
      )}
    />
  );

  return (
    <View testID="alerts-screen" style={[styles.container, { backgroundColor: colors.background }]}>
      <View
        testID="alerts-content"
        style={[styles.content, tablet ? styles.split : null, dimmed ? { opacity: 0.5 } : null]}
      >
        <View style={tablet ? styles.listPane : styles.content}>{list}</View>
        {tablet ? (
          <View testID="alerts-detail-pane" style={[styles.detailPane, { borderColor: colors.border }]}>
            {detail ? (
              <AlertDetail alert={detail} dimmed={dimmed} onOpen={() => open(detail.id)} />
            ) : null}
          </View>
        ) : null}
      </View>
    </View>
  );
}

function Notice({ children }: { children: React.ReactNode }) {
  return <View style={styles.notice}>{children}</View>;
}

function Filter({
  id,
  label,
  selected,
  onPress,
}: {
  id: AlertFilter;
  label: string;
  selected: boolean;
  onPress: () => void;
}) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  return (
    <TouchableOpacity
      testID={`alerts-filter-${id}`}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ selected }}
      activeOpacity={0.7}
      onPress={onPress}
      style={[
        styles.filter,
        {
          minHeight: minTouchTarget,
          paddingHorizontal: spacing.md,
          backgroundColor: selected ? colors.primary : colors.surfaceSubtle,
          marginRight: spacing.sm,
        },
      ]}
    >
      <Text style={[typography.body, { color: selected ? colors.primaryText : colors.text, fontWeight: "600" }]}>
        {label}
      </Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  center: { flex: 1, alignItems: "center", justifyContent: "center" },
  content: { flex: 1 },
  split: { flexDirection: "row" },
  listPane: { flex: 2 },
  detailPane: { flex: 3, borderLeftWidth: 1 },
  toolbar: { flexDirection: "row", alignItems: "center" },
  markAll: { minHeight: 44, paddingHorizontal: 12 },
  filters: { flexDirection: "row" },
  filter: { borderRadius: 22, alignItems: "center", justifyContent: "center" },
  notice: { marginBottom: 8, borderRadius: 8, overflow: "hidden" },
  footer: { alignItems: "center" },
});
