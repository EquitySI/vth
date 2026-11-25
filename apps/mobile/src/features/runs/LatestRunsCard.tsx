import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  TouchableOpacity,
  StyleSheet,
  AppState,
  type AppStateStatus,
} from "react-native";
import { useRouter, useFocusEffect } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { argv } from "../../api/argv";
import type { Run, RunsPage } from "../../api/types";
import { formatPercent, formatRatio } from "./format";

export function LatestRunsCard() {
  const router = useRouter();
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [runs, setRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const isFocusedRef = useRef<boolean>(true);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const fetchLatestRuns = useCallback(async () => {
    if (!transport) return;
    try {
      setError(null);
      const res = await transport.run(argv.runsList({ pageSize: 5 }));
      if (res.ok && res.data) {
        const pageData = res.data as RunsPage;
        setRuns(pageData.items || []);
      } else if (res.error) {
        setError(res.error.message || tRef.current.runs.failedToLoadRuns);
      }
    } catch (err: any) {
      setError(err.message || tRef.current.runs.failedToLoadRuns);
    } finally {
      setLoading(false);
    }
  }, [transport]);

  const stopTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const startTimer = useCallback(() => {
    stopTimer();
    if (isFocusedRef.current && AppState.currentState === "active") {
      timerRef.current = setInterval(() => {
        void fetchLatestRuns();
      }, 30000);
    }
  }, [stopTimer, fetchLatestRuns]);

  useFocusEffect(
    useCallback(() => {
      isFocusedRef.current = true;
      void fetchLatestRuns();
      startTimer();

      return () => {
        isFocusedRef.current = false;
        stopTimer();
      };
    }, [fetchLatestRuns, startTimer, stopTimer])
  );

  useEffect(() => {
    const handleAppStateChange = (nextState: AppStateStatus) => {
      if (nextState === "active" && isFocusedRef.current) {
        void fetchLatestRuns();
        startTimer();
      } else {
        stopTimer();
      }
    };

    const sub = AppState.addEventListener("change", handleAppStateChange);
    return () => {
      sub.remove();
      stopTimer();
    };
  }, [fetchLatestRuns, startTimer, stopTimer]);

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
    <Card style={styles.card} testID="card-latest-runs">
      <View style={styles.header}>
        <Text
          style={[
            styles.heading,
            typography.heading,
            { color: colors.text, fontWeight: "700" },
          ]}
        >
          {t.runs.latestRuns}
        </Text>
        <TouchableOpacity
          onPress={() => router.push("/(tabs)/runs" as any)}
          style={{ minHeight: minTouchTarget, justifyContent: "center" }}
          accessibilityRole="button"
          accessibilityLabel={t.runs.viewAllA11y}
        >
          <Text
            style={[
              typography.caption,
              { color: colors.primary, fontWeight: "600" },
            ]}
          >
            {t.runs.viewAll}
          </Text>
        </TouchableOpacity>
      </View>

      {loading && runs.length === 0 ? (
        <Loading title={t.runs.loadingLatestRuns} />
      ) : error ? (
        <ErrorState message={error} onRetry={fetchLatestRuns} />
      ) : runs.length === 0 ? (
        <View style={[styles.emptyContainer, { padding: spacing.md }]}>
          <Text style={[typography.body, { color: colors.textSecondary }]}>
            {t.runs.noRunsYet}
          </Text>
        </View>
      ) : (
        <View style={styles.list}>
          {runs.map((run, idx) => {
            const totRet =
              typeof run.metrics?.total_return === "number"
                ? formatPercent(run.metrics.total_return, true)
                : "-";
            const sharpe =
              typeof run.metrics?.sharpe_ratio === "number"
                ? formatRatio(run.metrics.sharpe_ratio)
                : "-";

            return (
              <TouchableOpacity
                key={run.id}
                style={[
                  styles.runRow,
                  {
                    minHeight: minTouchTarget,
                    borderBottomColor: colors.border,
                    borderBottomWidth: idx < runs.length - 1 ? 1 : 0,
                    paddingVertical: spacing.sm,
                  },
                ]}
                onPress={() => router.push(`/(tabs)/runs/${run.id}` as any)}
                activeOpacity={0.7}
                accessibilityRole="button"
                accessibilityLabel={`Run ${run.id}, alpha ${run.alpha}, state ${run.state}`}
                testID={`latest-run-item-${run.id}`}
              >
                <View style={{ flex: 1 }}>
                  <View style={styles.rowTop}>
                    <Text
                      style={[
                        typography.body,
                        { color: colors.text, fontWeight: "600" },
                      ]}
                    >
                      {run.alpha}
                    </Text>
                    <View style={styles.badgeRow}>
                      <Badge label={run.kind} color="neutral" />
                      <View style={{ width: 4 }} />
                      <Badge
                        label={run.state}
                        color={getStateBadgeColor(run.state)}
                      />
                    </View>
                  </View>
                  <View style={[styles.rowBottom, { marginTop: 4 }]}>
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary },
                      ]}
                    >
                      {run.id} • Ret: {totRet} • Sharpe: {sharpe}
                    </Text>
                  </View>
                </View>
                <Text style={[styles.arrow, { color: colors.textSecondary }]}>
                  ›
                </Text>
              </TouchableOpacity>
            );
          })}
        </View>
      )}
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 16,
  },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 8,
  },
  heading: {
    textAlign: "left",
  },
  emptyContainer: {
    alignItems: "center",
    justifyContent: "center",
    paddingVertical: 16,
  },
  list: {
    width: "100%",
  },
  runRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  rowTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingRight: 8,
  },
  badgeRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  rowBottom: {
    flexDirection: "row",
  },
  arrow: {
    fontSize: 20,
    fontWeight: "600",
    marginLeft: 8,
  },
});
