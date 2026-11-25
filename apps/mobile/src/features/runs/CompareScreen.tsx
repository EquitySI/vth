import React, { useCallback, useEffect, useRef, useState } from "react";
import { View, Text, ScrollView, StyleSheet } from "react-native";
import { useLocalSearchParams } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Card } from "../../components/Card";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { argv } from "../../api/argv";
import type { RunCompare } from "../../api/types";
import { formatMetric } from "./format";
import { LineChart } from "./LineChart";

export function CompareScreen() {
  const { id1, id2 } = useLocalSearchParams<{ id1?: string; id2?: string }>();
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [compareData, setCompareData] = useState<RunCompare | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const fetchCompare = useCallback(async () => {
    if (!transport || !id1 || !id2) return;
    setLoading(true);
    setError(null);
    try {
      const res = await transport.run(argv.runsCompare(id1, id2, 400));
      if (res.ok && res.data) {
        setCompareData(res.data as RunCompare);
      } else if (res.error) {
        setError(res.error.message || tRef.current.runs.failedToCompareRuns);
      }
    } catch (err: any) {
      setError(err.message || tRef.current.runs.failedToCompareRuns);
    } finally {
      setLoading(false);
    }
  }, [transport, id1, id2]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void fetchCompare();
      }
    });
    return () => {
      active = false;
    };
  }, [fetchCompare]);

  if (!id1 || !id2) {
    return (
      <View
        style={[
          styles.container,
          { backgroundColor: colors.background, padding: spacing.md },
        ]}
      >
        <ErrorState message={t.runs.selectTwoRunsToCompare} />
      </View>
    );
  }

  if (loading && !compareData) {
    return (
      <Loading
        title={t.runs.comparingRuns(id1, id2)}
        testID="loading-compare"
      />
    );
  }

  if (error || !compareData) {
    return (
      <View
        style={[
          styles.container,
          { backgroundColor: colors.background, padding: spacing.md },
        ]}
      >
        <ErrorState message={error || t.runs.comparisonFailed} onRetry={fetchCompare} />
      </View>
    );
  }

  const datetime = compareData.equity?.datetime || [];
  const series1 = (compareData.equity?.[id1] as (number | null)[]) || [];
  const series2 = (compareData.equity?.[id2] as (number | null)[]) || [];

  const metrics1 = compareData.metrics?.[id1] || {};
  const metrics2 = compareData.metrics?.[id2] || {};
  const allMetricKeys = Array.from(
    new Set([...Object.keys(metrics1), ...Object.keys(metrics2)])
  );

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={{ padding: spacing.md }}
      testID="compare-screen"
    >
      <Card style={styles.card}>
        <Text
          style={[
            typography.heading,
            { color: colors.text, fontWeight: "700", marginBottom: spacing.xs },
          ]}
        >
          {t.runs.compareRunsTitle}
        </Text>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, marginBottom: spacing.md },
          ]}
        >
          {id1} vs {id2}
        </Text>

        {/* Dual curve Line Chart */}
        <LineChart
          datetime={datetime}
          compareSeries={{
            id1,
            data1: series1,
            id2,
            data2: series2,
          }}
          height={240}
          testID="compare-chart"
        />
      </Card>

      {/* Metrics Table: one column per run */}
      <Card style={styles.card}>
        <Text
          style={[
            typography.body,
            { color: colors.text, fontWeight: "700", marginBottom: spacing.sm },
          ]}
        >
          {t.runs.metricsComparison}
        </Text>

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
          <Text
            style={[
              styles.metricCol,
              typography.caption,
              { color: colors.textSecondary, fontWeight: "700" },
            ]}
          >
            {t.runs.metricColumn}
          </Text>
          <Text
            style={[
              styles.valCol,
              typography.caption,
              { color: colors.primary, fontWeight: "700" },
            ]}
          >
            {id1}
          </Text>
          <Text
            style={[
              styles.valCol,
              typography.caption,
              { color: colors.warning, fontWeight: "700" },
            ]}
          >
            {id2}
          </Text>
        </View>

        {allMetricKeys.map((key, idx) => (
          <View
            key={key}
            style={[
              styles.tableRow,
              {
                borderBottomColor: colors.border,
                borderBottomWidth: idx < allMetricKeys.length - 1 ? 1 : 0,
              },
            ]}
          >
            <Text
              style={[
                styles.metricCol,
                typography.caption,
                { color: colors.text, textTransform: "capitalize" },
              ]}
            >
              {key.replace(/_/g, " ")}
            </Text>
            <Text
              style={[
                styles.valCol,
                typography.caption,
                { color: colors.text, fontWeight: "600" },
              ]}
              testID={`metric-${id1}-${key}`}
            >
              {formatMetric(key, metrics1[key])}
            </Text>
            <Text
              style={[
                styles.valCol,
                typography.caption,
                { color: colors.text, fontWeight: "600" },
              ]}
              testID={`metric-${id2}-${key}`}
            >
              {formatMetric(key, metrics2[key])}
            </Text>
          </View>
        ))}
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  card: {
    padding: 16,
    marginBottom: 12,
  },
  tableRow: {
    flexDirection: "row",
    paddingVertical: 8,
    alignItems: "center",
  },
  metricCol: {
    flex: 1.4,
    paddingRight: 8,
  },
  valCol: {
    flex: 1,
    textAlign: "right",
  },
});
