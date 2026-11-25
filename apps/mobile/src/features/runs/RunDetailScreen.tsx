import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  StyleSheet,
} from "react-native";
import { useLocalSearchParams, useFocusEffect } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Badge } from "../../components/Badge";
import { Card } from "../../components/Card";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Button } from "../../components/Button";
import { argv } from "../../api/argv";
import type { Columns, Run, StepsPage, TradesPage } from "../../api/types";
import { formatMetric, formatTime } from "./format";
import { LineChart } from "./LineChart";

const BACKTEST_METRIC_KEYS = [
  "total_return",
  "cagr",
  "sharpe_ratio",
  "sortino_ratio",
  "max_drawdown",
  "calmar_ratio",
  "win_rate",
  "profit_factor",
  "trades",
  "fees_paid",
];

const OPT_METRIC_KEYS = [
  "objective",
  "combinations",
  "best_train",
  "best_test",
  "rank_correlation",
  "split_time",
];

export function RunDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [run, setRun] = useState<Run | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Backtest series
  const [equityColumns, setEquityColumns] = useState<Columns | null>(null);
  const [tradesPage, setTradesPage] = useState<TradesPage | null>(null);
  const [currentTradesPage, setCurrentTradesPage] = useState<number>(1);
  const [loadingTrades, setLoadingTrades] = useState<boolean>(false);

  // Optimization steps
  const [stepsPage, setStepsPage] = useState<StepsPage | null>(null);
  const [currentStepsPage, setCurrentStepsPage] = useState<number>(1);
  const [loadingSteps, setLoadingSteps] = useState<boolean>(false);

  const isFocusedRef = useRef<boolean>(true);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const fetchRun = useCallback(async () => {
    if (!transport || !id) return;
    try {
      const res = await transport.run(argv.runsShow(id));
      if (res.ok && res.data) {
        const r = (res.data as any).run as Run;
        setRun(r);
        return r;
      } else if (res.error) {
        setError(res.error.message || tRef.current.runs.runNotFoundId(id));
      }
    } catch (err: any) {
      setError(err.message || tRef.current.runs.failedToLoadRun);
    } finally {
      setLoading(false);
    }
    return null;
  }, [transport, id]);

  const fetchEquitySeries = useCallback(
    async (runId: string) => {
      if (!transport) return;
      try {
        const res = await transport.run(argv.runsSeriesEquity(runId, 400));
        if (res.ok && res.data) {
          setEquityColumns(res.data as Columns);
        }
      } catch {
        // Equity series may fail if empty or non-backtest
      }
    },
    [transport]
  );

  const fetchTrades = useCallback(
    async (runId: string, pageNum: number) => {
      if (!transport) return;
      setLoadingTrades(true);
      try {
        const res = await transport.run(
          argv.runsSeriesTrades(runId, pageNum, 50)
        );
        if (res.ok && res.data) {
          setTradesPage(res.data as TradesPage);
          setCurrentTradesPage(pageNum);
        }
      } catch {
        // Ignore or handled
      } finally {
        setLoadingTrades(false);
      }
    },
    [transport]
  );

  const fetchSteps = useCallback(
    async (runId: string, pageNum: number) => {
      if (!transport) return;
      setLoadingSteps(true);
      try {
        const res = await transport.run(argv.runsSteps(runId, pageNum, 25));
        if (res.ok && res.data) {
          setStepsPage(res.data as StepsPage);
          setCurrentStepsPage(pageNum);
        }
      } catch {
        // Ignore or handled
      } finally {
        setLoadingSteps(false);
      }
    },
    [transport]
  );

  const loadAll = useCallback(async () => {
    setLoading(true);
    const r = await fetchRun();
    if (r) {
      if (r.kind === "backtest") {
        void fetchEquitySeries(r.id);
        void fetchTrades(r.id, 1);
      } else if (r.kind === "optimization") {
        void fetchSteps(r.id, 1);
      }
    }
  }, [fetchRun, fetchEquitySeries, fetchTrades, fetchSteps]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void loadAll();
      }
    });
    return () => {
      active = false;
    };
  }, [loadAll]);

  // Polling every 10s while state === 'running'
  const isRunning = run?.state === "running";

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const startPolling = useCallback(() => {
    stopPolling();
    if (isFocusedRef.current && isRunning && run) {
      pollTimerRef.current = setInterval(async () => {
        const updated = await fetchRun();
        if (updated?.kind === "backtest") {
          void fetchEquitySeries(updated.id);
        }
      }, 10000);
    }
  }, [stopPolling, isRunning, run, fetchRun, fetchEquitySeries]);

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

  if (loading && !run) {
    return <Loading title={t.runs.loadingRunDetails} testID="loading-run-detail" />;
  }

  if (error || !run) {
    return (
      <View style={[styles.container, { backgroundColor: colors.background, padding: spacing.md }]}>
        <ErrorState message={error || t.runs.runNotFound} onRetry={loadAll} />
      </View>
    );
  }

  const isBacktest = run.kind === "backtest";
  const isOptimization = run.kind === "optimization";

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

  // Convert equity columns to arrays
  const dtArray = (equityColumns?.datetime || []).map(String);
  const eqArray = (equityColumns?.equity || []).map((v) =>
    v !== null && v !== undefined ? Number(v) : null
  );
  const ddArray = (equityColumns?.drawdown || []).map((v) =>
    v !== null && v !== undefined ? Number(v) : null
  );

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={{ padding: spacing.md }}
      testID="run-detail-screen"
    >
      {/* Header Info */}
      <Card style={styles.headerCard}>
        <View style={styles.headerRow}>
          <View style={{ flex: 1 }}>
            <Text
              style={[
                typography.heading,
                { color: colors.text, fontWeight: "700" },
              ]}
            >
              {run.alpha}
            </Text>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginTop: 2 },
              ]}
            >
              {t.runs.idDatasetLine(run.id, run.dataset)}
            </Text>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginTop: 2 },
              ]}
            >
              {t.runs.profileCreatedLine(run.profile, formatTime(run.created))}
            </Text>
          </View>
          <View style={styles.badgeCol}>
            <Badge label={run.kind} color="neutral" />
            <View style={{ height: 4 }} />
            <Badge label={run.state} color={getStateBadgeColor(run.state)} />
          </View>
        </View>

        {/* Failed Error Banner */}
        {run.error && (
          <View
            style={[
              styles.errorBanner,
              {
                backgroundColor: colors.dangerBg,
                borderColor: colors.danger,
                marginTop: spacing.sm,
              },
            ]}
            testID="run-error-banner"
          >
            <Text
              style={[
                typography.body,
                { color: colors.danger, fontWeight: "600" },
              ]}
            >
              {t.runs.errorPrefix(run.error)}
            </Text>
          </View>
        )}
      </Card>

      {/* Metrics Grid */}
      <Card style={styles.metricsCard}>
        <Text
          style={[
            typography.body,
            { color: colors.text, fontWeight: "700", marginBottom: spacing.sm },
          ]}
        >
          {t.runs.keyMetrics}
        </Text>
        <View style={styles.grid}>
          {isBacktest &&
            BACKTEST_METRIC_KEYS.map((k) => (
              <View key={k} style={styles.gridItem}>
                <Text
                  style={[
                    typography.caption,
                    { color: colors.textSecondary, textTransform: "capitalize" },
                  ]}
                >
                  {k.replace(/_/g, " ")}
                </Text>
                <Text
                  style={[
                    typography.body,
                    { color: colors.text, fontWeight: "600", marginTop: 2 },
                  ]}
                  testID={`metric-${k}`}
                >
                  {formatMetric(k, run.metrics?.[k])}
                </Text>
              </View>
            ))}

          {isOptimization &&
            OPT_METRIC_KEYS.map((k) => (
              <View key={k} style={styles.gridItem}>
                <Text
                  style={[
                    typography.caption,
                    { color: colors.textSecondary, textTransform: "capitalize" },
                  ]}
                >
                  {k.replace(/_/g, " ")}
                </Text>
                <Text
                  style={[
                    typography.body,
                    { color: colors.text, fontWeight: "600", marginTop: 2 },
                  ]}
                  testID={`metric-${k}`}
                >
                  {formatMetric(k, run.metrics?.[k])}
                </Text>
              </View>
            ))}
        </View>

        {/* Optimization Warning line */}
        {isOptimization && run.metrics?.warning && (
          <View style={[styles.warningLine, { marginTop: spacing.sm }]}>
            <Text
              style={[
                typography.caption,
                { color: colors.warning, fontWeight: "600" },
              ]}
            >
              {t.runs.warningPrefix(String(run.metrics.warning))}
            </Text>
          </View>
        )}
      </Card>

      {/* Backtest: Equity & Drawdown Chart */}
      {isBacktest && (
        <Card style={styles.chartCard}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "700", marginBottom: spacing.xs },
            ]}
          >
            {t.runs.equityAndDrawdown}
          </Text>
          {dtArray.length > 0 ? (
            <LineChart
              datetime={dtArray}
              equity={eqArray}
              drawdown={ddArray}
              height={220}
              testID="backtest-equity-chart"
            />
          ) : (
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, paddingVertical: 16 },
              ]}
            >
              {t.runs.noSeriesData}
            </Text>
          )}
        </Card>
      )}

      {/* Backtest: Trades Table with Paging */}
      {isBacktest && (
        <Card style={styles.tradesCard}>
          <View style={styles.tradesHeader}>
            <Text
              style={[
                typography.body,
                { color: colors.text, fontWeight: "700" },
              ]}
            >
              {t.runs.tradesTitle(tradesPage?.total ?? 0)}
            </Text>
            {tradesPage && (
              <View style={styles.pagingControls}>
                <Button
                  title="‹"
                  onPress={() => fetchTrades(run.id, currentTradesPage - 1)}
                  disabled={currentTradesPage <= 1 || loadingTrades}
                  variant="outline"
                  style={styles.pageBtn}
                  testID="btn-trades-prev"
                />
                <Text
                  style={[
                    typography.caption,
                    {
                      color: colors.textSecondary,
                      marginHorizontal: spacing.sm,
                      alignSelf: "center",
                    },
                  ]}
                >
                  {t.runs.pageOf(
                    currentTradesPage,
                    Math.max(1, Math.ceil((tradesPage.total || 1) / 50))
                  )}
                </Text>
                <Button
                  title="›"
                  onPress={() => fetchTrades(run.id, currentTradesPage + 1)}
                  disabled={
                    currentTradesPage >=
                      Math.ceil((tradesPage.total || 1) / 50) || loadingTrades
                  }
                  variant="outline"
                  style={styles.pageBtn}
                  testID="btn-trades-next"
                />
              </View>
            )}
          </View>

          {loadingTrades ? (
            <Loading title={t.runs.loadingTrades} />
          ) : tradesPage && tradesPage.rows && tradesPage.rows.length > 0 ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={true}>
              <View>
                {/* Columns */}
                <View
                  style={[
                    styles.tableRow,
                    {
                      borderBottomColor: colors.border,
                      borderBottomWidth: 1,
                      backgroundColor: colors.surfaceSubtle,
                    },
                  ]}
                >
                  {tradesPage.columns.map((col, idx) => (
                    <Text
                      key={idx}
                      style={[
                        styles.tableCell,
                        typography.caption,
                        { color: colors.textSecondary, fontWeight: "700" },
                      ]}
                    >
                      {col}
                    </Text>
                  ))}
                </View>
                {/* Rows */}
                {tradesPage.rows.map((row, rIdx) => (
                  <View
                    key={rIdx}
                    style={[
                      styles.tableRow,
                      {
                        borderBottomColor: colors.border,
                        borderBottomWidth:
                          rIdx < tradesPage.rows.length - 1 ? 1 : 0,
                      },
                    ]}
                  >
                    {row.map((val, cIdx) => (
                      <Text
                        key={cIdx}
                        style={[
                          styles.tableCell,
                          typography.caption,
                          { color: colors.text },
                        ]}
                      >
                        {formatMetric(tradesPage.columns[cIdx], val)}
                      </Text>
                    ))}
                  </View>
                ))}
              </View>
            </ScrollView>
          ) : (
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, paddingVertical: 12 },
              ]}
            >
              {t.runs.noTradesRecorded}
            </Text>
          )}
        </Card>
      )}

      {/* Optimization: Steps Table with Paging */}
      {isOptimization && (
        <Card style={styles.tradesCard}>
          <View style={styles.tradesHeader}>
            <Text
              style={[
                typography.body,
                { color: colors.text, fontWeight: "700" },
              ]}
            >
              {t.runs.optimizationStepsTitle(stepsPage?.total ?? 0)}
            </Text>
            {stepsPage && (
              <View style={styles.pagingControls}>
                <Button
                  title="‹"
                  onPress={() => fetchSteps(run.id, currentStepsPage - 1)}
                  disabled={currentStepsPage <= 1 || loadingSteps}
                  variant="outline"
                  style={styles.pageBtn}
                  testID="btn-steps-prev"
                />
                <Text
                  style={[
                    typography.caption,
                    {
                      color: colors.textSecondary,
                      marginHorizontal: spacing.sm,
                      alignSelf: "center",
                    },
                  ]}
                >
                  {t.runs.pageOf(
                    currentStepsPage,
                    Math.max(1, Math.ceil((stepsPage.total || 1) / 25))
                  )}
                </Text>
                <Button
                  title="›"
                  onPress={() => fetchSteps(run.id, currentStepsPage + 1)}
                  disabled={
                    currentStepsPage >=
                      Math.ceil((stepsPage.total || 1) / 25) || loadingSteps
                  }
                  variant="outline"
                  style={styles.pageBtn}
                  testID="btn-steps-next"
                />
              </View>
            )}
          </View>

          {loadingSteps ? (
            <Loading title={t.runs.loadingSteps} />
          ) : stepsPage && stepsPage.steps && stepsPage.steps.length > 0 ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={true}>
              <View>
                <View
                  style={[
                    styles.tableRow,
                    {
                      borderBottomColor: colors.border,
                      borderBottomWidth: 1,
                      backgroundColor: colors.surfaceSubtle,
                    },
                  ]}
                >
                  <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.runs.colRank}</Text>
                  <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.runs.colIndex}</Text>
                  <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary, width: 140 }]}>{t.runs.colParams}</Text>
                  <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.runs.colTrain}</Text>
                  <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.runs.colTest}</Text>
                  <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.runs.colTrades}</Text>
                </View>

                {stepsPage.steps.map((st, idx) => (
                  <View
                    key={idx}
                    style={[
                      styles.tableRow,
                      {
                        borderBottomColor: colors.border,
                        borderBottomWidth: idx < stepsPage.steps.length - 1 ? 1 : 0,
                      },
                    ]}
                  >
                    <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{st.rank ?? "-"}</Text>
                    <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{st.index}</Text>
                    <Text style={[styles.tableCell, typography.caption, { color: colors.text, width: 140 }]}>{JSON.stringify(st.params)}</Text>
                    <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("train", st.train)}</Text>
                    <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("test", st.test)}</Text>
                    <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("trades", st.trades)}</Text>
                  </View>
                ))}
              </View>
            </ScrollView>
          ) : (
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, paddingVertical: 12 },
              ]}
            >
              {t.runs.noStepsAvailable}
            </Text>
          )}
        </Card>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  headerCard: {
    padding: 16,
    marginBottom: 8,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  badgeCol: {
    alignItems: "flex-end",
  },
  errorBanner: {
    padding: 10,
    borderRadius: 8,
    borderWidth: 1,
  },
  metricsCard: {
    padding: 16,
    marginBottom: 8,
  },
  grid: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
  },
  gridItem: {
    width: "48%",
    paddingVertical: 6,
  },
  warningLine: {
    paddingTop: 4,
  },
  chartCard: {
    padding: 16,
    marginBottom: 8,
  },
  tradesCard: {
    padding: 16,
    marginBottom: 16,
  },
  tradesHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 12,
  },
  pagingControls: {
    flexDirection: "row",
    alignItems: "center",
  },
  pageBtn: {
    minWidth: 32,
    minHeight: 32,
    paddingHorizontal: 8,
    paddingVertical: 4,
  },
  tableRow: {
    flexDirection: "row",
    paddingVertical: 8,
  },
  tableCell: {
    width: 100,
    paddingHorizontal: 6,
  },
});
