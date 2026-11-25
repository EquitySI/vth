import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  FlatList,
  TouchableOpacity,
  StyleSheet,
  RefreshControl,
  ScrollView,
} from "react-native";
import { useLocalSearchParams, useRouter, useFocusEffect } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Badge } from "../../components/Badge";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { EmptyState } from "../../components/EmptyState";
import { Button } from "../../components/Button";
import { argv } from "../../api/argv";
import type { Run, RunsPage } from "../../api/types";
import { formatPercent, formatRatio, formatTime } from "./format";

export function RunsScreen() {
  const router = useRouter();
  const searchParams = useLocalSearchParams<{ alpha?: string }>();
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  // Filters
  const [selectedAlpha, setSelectedAlpha] = useState<string | undefined>(
    searchParams.alpha
  );
  const [selectedState, setSelectedState] = useState<string | undefined>(undefined);
  const [selectedKind, setSelectedKind] = useState<string | undefined>(undefined);
  const [alphaChoices, setAlphaChoices] = useState<string[]>([]);

  // Paging & Data
  const [runs, setRuns] = useState<Run[]>([]);
  const [page, setPage] = useState<number>(1);
  const [total, setTotal] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [loadingMore, setLoadingMore] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Selection mode for Compare
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const isFocusedRef = useRef<boolean>(true);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  // Fetch alphas for filter dropdown/chips
  useEffect(() => {
    if (!transport) return;
    let mounted = true;
    transport
      .run(argv.alphasList())
      .then((res) => {
        if (!mounted) return;
        if (res.ok && res.data) {
          const items = (res.data as any).items || [];
          const names = items.map((it: any) => it.name).filter(Boolean);
          setAlphaChoices(names);
        }
      })
      .catch(() => {
        // Fallback or ignore
      });
    return () => {
      mounted = false;
    };
  }, [transport]);

  // Sync param if changed externally
  useEffect(() => {
    if (searchParams.alpha !== undefined) {
      void Promise.resolve().then(() => {
        setSelectedAlpha(searchParams.alpha);
      });
    }
  }, [searchParams.alpha]);

  // Load runs
  const fetchRuns = useCallback(
    async (targetPage: number, isRefresh = false) => {
      if (!transport) return;
      if (targetPage === 1 && !isRefresh) {
        setLoading(true);
      }
      try {
        setError(null);
        const args = argv.runsList({
          page: targetPage,
          pageSize: 20,
          alpha: selectedAlpha || undefined,
          state: selectedState || undefined,
          kind: selectedKind || undefined,
        });
        const res = await transport.run(args);
        if (res.ok && res.data) {
          const pageData = res.data as RunsPage;
          if (targetPage === 1) {
            setRuns(pageData.items || []);
          } else {
            setRuns((prev) => [...prev, ...(pageData.items || [])]);
          }
          setPage(pageData.page);
          setTotal(pageData.total);
        } else if (res.error) {
          setError(res.error.message || tRef.current.runs.failedToLoadRuns);
        }
      } catch (err: any) {
        setError(err.message || tRef.current.runs.failedToLoadRuns);
      } finally {
        setLoading(false);
        setRefreshing(false);
        setLoadingMore(false);
      }
    },
    [transport, selectedAlpha, selectedState, selectedKind]
  );

  // Filter change resets to page 1
  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void fetchRuns(1);
      }
    });
    return () => {
      active = false;
    };
  }, [selectedAlpha, selectedState, selectedKind, fetchRuns]);

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    void fetchRuns(1, true);
  }, [fetchRuns]);

  const onEndReached = useCallback(() => {
    if (loading || loadingMore || refreshing) return;
    // Paging loads page 2 only when 1 * 20 < total, and stops at last page
    if (page * 20 < total) {
      setLoadingMore(true);
      void fetchRuns(page + 1);
    }
  }, [loading, loadingMore, refreshing, page, total, fetchRuns]);

  // Polling every 10s while any loaded run has state running
  const hasRunningRun = runs.some((r) => r.state === "running");

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const startPolling = useCallback(() => {
    stopPolling();
    if (isFocusedRef.current && hasRunningRun) {
      pollTimerRef.current = setInterval(() => {
        void fetchRuns(1, true);
      }, 10000);
    }
  }, [stopPolling, hasRunningRun, fetchRuns]);

  useFocusEffect(
    useCallback(() => {
      isFocusedRef.current = true;
      startPolling();

      return () => {
        isFocusedRef.current = false;
        stopPolling();
      };
    }, [startPolling, stopPolling])
  );

  useEffect(() => {
    startPolling();
    return () => {
      stopPolling();
    };
  }, [startPolling, stopPolling]);

  const toggleSelectRun = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) {
        return prev.filter((item) => item !== id);
      }
      if (prev.length >= 2) {
        return [prev[1], id];
      }
      return [...prev, id];
    });
  };

  const handleRunPress = (run: Run) => {
    if (selectedIds.length > 0) {
      toggleSelectRun(run.id);
    } else {
      router.push(`/(tabs)/runs/${run.id}` as any);
    }
  };

  const handleRunLongPress = (run: Run) => {
    toggleSelectRun(run.id);
  };

  const handleComparePress = () => {
    if (selectedIds.length === 2) {
      router.push({
        pathname: "/(tabs)/runs/compare" as any,
        params: { id1: selectedIds[0], id2: selectedIds[1] },
      });
    }
  };

  const getStateBadgeColor = (st: string) => {
    switch (st) {
      case "succeeded":
        return "green";
      case "failed":
        return "red";
      case "running":
        return "amber";
      default:
        return "neutral";
    }
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      {/* Compare Bar if items selected */}
      {selectedIds.length > 0 && (
        <View
          style={[
            styles.compareBar,
            {
              backgroundColor: colors.surfaceSubtle,
              borderColor: colors.border,
            },
          ]}
          testID="compare-bar"
        >
          <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
            {selectedIds.length === 2
              ? t.runs.readyToCompare(selectedIds[0], selectedIds[1])
              : t.runs.selectOneMoreToCompare(selectedIds.length)}
          </Text>
          <View style={styles.compareActions}>
            {selectedIds.length === 2 && (
              <Button
                title={t.runs.compare}
                onPress={handleComparePress}
                variant="primary"
                testID="btn-compare-now"
                style={{ marginRight: spacing.sm }}
              />
            )}
            <Button
              title={t.common.cancel}
              onPress={() => setSelectedIds([])}
              variant="outline"
              testID="btn-cancel-compare"
            />
          </View>
        </View>
      )}

      {/* Filter Chips Bar */}
      <View style={[styles.filterBar, { borderBottomColor: colors.border }]}>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.filterScroll}
        >
          {/* State Filter */}
          <View style={styles.chipGroup}>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginRight: 4, alignSelf: "center" },
              ]}
            >
              {t.runs.stateFilter}
            </Text>
            {(["all", "running", "succeeded", "failed", "cancelled"] as const).map(
              (st) => {
                const active =
                  st === "all" ? !selectedState : selectedState === st;
                return (
                  <TouchableOpacity
                    key={st}
                    style={[
                      styles.filterChip,
                      {
                        backgroundColor: active
                          ? colors.primary
                          : colors.surfaceSubtle,
                        borderColor: colors.border,
                      },
                    ]}
                    onPress={() =>
                      setSelectedState(st === "all" ? undefined : st)
                    }
                    accessibilityRole="button"
                    accessibilityLabel={`Filter state ${st}`}
                    testID={`filter-state-${st}`}
                  >
                    <Text
                      style={[
                        typography.caption,
                        {
                          color: active ? colors.primaryText : colors.text,
                          fontWeight: active ? "700" : "500",
                        },
                      ]}
                    >
                      {st === "all" ? t.common.allLower : st}
                    </Text>
                  </TouchableOpacity>
                );
              }
            )}
          </View>

          {/* Kind Filter */}
          <View style={styles.chipGroup}>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginRight: 4, alignSelf: "center" },
              ]}
            >
              {t.runs.kindFilter}
            </Text>
            {(["all", "backtest", "optimization"] as const).map((k) => {
              const active = k === "all" ? !selectedKind : selectedKind === k;
              return (
                <TouchableOpacity
                  key={k}
                  style={[
                    styles.filterChip,
                    {
                      backgroundColor: active
                        ? colors.primary
                        : colors.surfaceSubtle,
                      borderColor: colors.border,
                    },
                  ]}
                  onPress={() => setSelectedKind(k === "all" ? undefined : k)}
                  accessibilityRole="button"
                  accessibilityLabel={`Filter kind ${k}`}
                  testID={`filter-kind-${k}`}
                >
                  <Text
                    style={[
                      typography.caption,
                      {
                        color: active ? colors.primaryText : colors.text,
                        fontWeight: active ? "700" : "500",
                      },
                    ]}
                  >
                    {k === "all" ? t.common.allLower : k}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </View>

          {/* Alpha Filter */}
          {alphaChoices.length > 0 && (
            <View style={styles.chipGroup}>
              <Text
                style={[
                  typography.caption,
                  { color: colors.textSecondary, marginRight: 4, alignSelf: "center" },
                ]}
              >
                {t.runs.alphaFilter}
              </Text>
              <TouchableOpacity
                style={[
                  styles.filterChip,
                  {
                    backgroundColor: !selectedAlpha
                      ? colors.primary
                      : colors.surfaceSubtle,
                    borderColor: colors.border,
                  },
                ]}
                onPress={() => setSelectedAlpha(undefined)}
                accessibilityRole="button"
                testID="filter-alpha-all"
              >
                <Text
                  style={[
                    typography.caption,
                    {
                      color: !selectedAlpha ? colors.primaryText : colors.text,
                      fontWeight: !selectedAlpha ? "700" : "500",
                    },
                  ]}
                >
                  {t.common.allLower}
                </Text>
              </TouchableOpacity>
              {alphaChoices.map((a) => {
                const active = selectedAlpha === a;
                return (
                  <TouchableOpacity
                    key={a}
                    style={[
                      styles.filterChip,
                      {
                        backgroundColor: active
                          ? colors.primary
                          : colors.surfaceSubtle,
                        borderColor: colors.border,
                      },
                    ]}
                    onPress={() => setSelectedAlpha(active ? undefined : a)}
                    accessibilityRole="button"
                    testID={`filter-alpha-${a}`}
                  >
                    <Text
                      style={[
                        typography.caption,
                        {
                          color: active ? colors.primaryText : colors.text,
                          fontWeight: active ? "700" : "500",
                        },
                      ]}
                    >
                      {a}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>
          )}
        </ScrollView>
      </View>

      {/* Main List */}
      {loading && runs.length === 0 ? (
        <Loading title={t.runs.loadingRuns} />
      ) : error ? (
        <ErrorState message={error} onRetry={() => fetchRuns(1)} />
      ) : runs.length === 0 ? (
        <EmptyState title={t.runs.noRunsMatchFilters} testID="runs-empty" />
      ) : (
        <FlatList
          data={runs}
          keyExtractor={(item) => item.id}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} />
          }
          onEndReached={onEndReached}
          onEndReachedThreshold={0.4}
          contentContainerStyle={{ padding: spacing.md }}
          ListFooterComponent={
            loadingMore ? (
              <View style={{ paddingVertical: 16 }}>
                <Loading title={t.runs.loadingMoreRuns} />
              </View>
            ) : undefined
          }
          renderItem={({ item }) => {
            const isSelected = selectedIds.includes(item.id);
            const totRet =
              typeof item.metrics?.total_return === "number"
                ? formatPercent(item.metrics.total_return, true)
                : "-";
            const sharpe =
              typeof item.metrics?.sharpe_ratio === "number"
                ? formatRatio(item.metrics.sharpe_ratio)
                : "-";

            return (
              <TouchableOpacity
                style={[
                  styles.runCard,
                  {
                    backgroundColor: isSelected
                      ? colors.surfaceSubtle
                      : colors.surface,
                    borderColor: isSelected ? colors.primary : colors.border,
                    borderWidth: isSelected ? 2 : 1,
                    minHeight: minTouchTarget,
                    padding: spacing.md,
                    marginBottom: spacing.sm,
                  },
                ]}
                onPress={() => handleRunPress(item)}
                onLongPress={() => handleRunLongPress(item)}
                activeOpacity={0.7}
                accessibilityRole="button"
                accessibilityLabel={`Run ${item.id}, ${item.alpha}, ${item.state}`}
                testID={`run-item-${item.id}`}
              >
                <View style={styles.cardHeader}>
                  <View style={{ flex: 1 }}>
                    <Text
                      style={[
                        typography.body,
                        { color: colors.text, fontWeight: "700" },
                      ]}
                    >
                      {item.alpha}
                    </Text>
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary, marginTop: 2 },
                      ]}
                    >
                      {item.id} • {formatTime(item.created)}
                    </Text>
                  </View>
                  <View style={styles.badgeGroup}>
                    <Badge label={item.kind} color="neutral" />
                    <View style={{ width: 4 }} />
                    <Badge
                      label={item.state}
                      color={getStateBadgeColor(item.state)}
                    />
                  </View>
                </View>

                <View style={[styles.cardFooter, { marginTop: spacing.sm }]}>
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.textSecondary },
                    ]}
                  >
                    {t.runs.datasetLabel} {item.dataset}
                  </Text>
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.text, fontWeight: "600" },
                    ]}
                  >
                    Return: {totRet} | Sharpe: {sharpe}
                  </Text>
                </View>
              </TouchableOpacity>
            );
          }}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  compareBar: {
    padding: 12,
    borderBottomWidth: 1,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  compareActions: {
    flexDirection: "row",
    alignItems: "center",
  },
  filterBar: {
    borderBottomWidth: 1,
    paddingVertical: 8,
  },
  filterScroll: {
    paddingHorizontal: 12,
    flexDirection: "row",
    alignItems: "center",
  },
  chipGroup: {
    flexDirection: "row",
    alignItems: "center",
    marginRight: 16,
  },
  filterChip: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 14,
    borderWidth: 1,
    marginRight: 6,
  },
  runCard: {
    borderRadius: 8,
  },
  cardHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  badgeGroup: {
    flexDirection: "row",
    alignItems: "center",
  },
  cardFooter: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
});
