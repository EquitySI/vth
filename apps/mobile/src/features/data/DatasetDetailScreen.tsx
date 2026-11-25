import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
} from "react-native";
import { useLocalSearchParams } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Card } from "../../components/Card";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { Badge } from "../../components/Badge";
import { argv } from "../../api/argv";
import type { DatasetShow, DataStats, Preview } from "../../api/types";
import { formatCount, formatMetric, formatTime } from "../runs/format";

export function DatasetDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [dataset, setDataset] = useState<DatasetShow | null>(null);
  const [stats, setStats] = useState<DataStats | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string | undefined>(undefined);

  const [loading, setLoading] = useState<boolean>(true);
  const [loadingPreview, setLoadingPreview] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const fetchDataset = useCallback(async () => {
    if (!transport || !id) return;
    setLoading(true);
    setError(null);
    try {
      const showRes = await transport.run(argv.dataShow(id));
      if (showRes.ok && showRes.data) {
        const ds = showRes.data as DatasetShow;
        setDataset(ds);
      } else if (showRes.error) {
        setError(showRes.error.message || tRef.current.data.datasetNotFoundNamed(id));
        return;
      }

      // Fetch stats with 30s timeout
      try {
        const statsRes = await transport.run(argv.dataStats(id), {
          timeoutMs: 30000,
        });
        if (statsRes.ok && statsRes.data) {
          setStats(statsRes.data as DataStats);
        }
      } catch {
        // Stats can fail or be omitted
      }
    } catch (err: any) {
      setError(err.message || tRef.current.data.failedToLoadDataset);
    } finally {
      setLoading(false);
    }
  }, [transport, id]);

  const fetchPreview = useCallback(
    async (sym?: string) => {
      if (!transport || !id) return;
      setLoadingPreview(true);
      try {
        const prevRes = await transport.run(argv.dataPreview(id, 50, sym));
        if (prevRes.ok && prevRes.data) {
          setPreview(prevRes.data as Preview);
        }
      } catch {
        // Preview fail
      } finally {
        setLoadingPreview(false);
      }
    },
    [transport, id]
  );

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void fetchDataset();
      }
    });
    return () => {
      active = false;
    };
  }, [fetchDataset]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void fetchPreview(selectedSymbol);
      }
    });
    return () => {
      active = false;
    };
  }, [fetchPreview, selectedSymbol]);

  if (loading && !dataset) {
    return <Loading title={t.data.loadingDataset} testID="loading-dataset" />;
  }

  if (error || !dataset) {
    return (
      <View
        style={[
          styles.container,
          { backgroundColor: colors.background, padding: spacing.md },
        ]}
      >
        <ErrorState
          message={error || t.data.datasetNotFound}
          onRetry={fetchDataset}
          testID="dataset-error-state"
        />
      </View>
    );
  }

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={{ padding: spacing.md }}
      testID="dataset-detail-screen"
    >
      {/* Header Info */}
      <Card style={styles.card}>
        <View style={styles.headerRow}>
          <View style={{ flex: 1 }}>
            <Text
              style={[
                typography.heading,
                { color: colors.text, fontWeight: "700" },
              ]}
            >
              {dataset.id}
            </Text>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginTop: 2 },
              ]}
            >
              {t.data.fileSizeLine(dataset.file, formatCount(dataset.size_bytes))}
            </Text>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginTop: 2 },
              ]}
            >
              {t.data.intervalRowsLine(
                dataset.interval || t.common.unknown,
                formatCount(dataset.rows)
              )}
            </Text>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginTop: 2 },
              ]}
            >
              {t.data.rangeLabel} {formatTime(dataset.start)} → {formatTime(dataset.end)}
            </Text>
          </View>
          {!dataset.valid && <Badge label={t.data.invalid} color="red" />}
        </View>
      </Card>

      {/* Preview Section */}
      <Card style={styles.card}>
        <Text
          style={[
            typography.body,
            { color: colors.text, fontWeight: "700", marginBottom: spacing.xs },
          ]}
        >
          {t.data.dataPreview}
        </Text>

        {/* Symbol Filter Chips */}
        {dataset.symbols && dataset.symbols.length > 0 && (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.symbolFilterScroll}
          >
            <TouchableOpacity
              style={[
                styles.symChip,
                {
                  backgroundColor: !selectedSymbol
                    ? colors.primary
                    : colors.surfaceSubtle,
                  borderColor: colors.border,
                },
              ]}
              onPress={() => setSelectedSymbol(undefined)}
              accessibilityRole="button"
              testID="preview-symbol-all"
            >
              <Text
                style={[
                  typography.caption,
                  {
                    color: !selectedSymbol ? colors.primaryText : colors.text,
                    fontWeight: !selectedSymbol ? "700" : "500",
                  },
                ]}
              >
                {t.common.all}
              </Text>
            </TouchableOpacity>
            {dataset.symbols.map((sym) => {
              const active = selectedSymbol === sym;
              return (
                <TouchableOpacity
                  key={sym}
                  style={[
                    styles.symChip,
                    {
                      backgroundColor: active
                        ? colors.primary
                        : colors.surfaceSubtle,
                      borderColor: colors.border,
                    },
                  ]}
                  onPress={() => setSelectedSymbol(active ? undefined : sym)}
                  accessibilityRole="button"
                  testID={`preview-symbol-${sym}`}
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
                    {sym}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </ScrollView>
        )}

        {/* Horizontally Scrollable Preview Table */}
        {loadingPreview ? (
          <Loading title={t.data.loadingPreview} />
        ) : preview && preview.rows && preview.rows.length > 0 ? (
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={true}
            style={styles.tableScroll}
            testID="preview-table-scroll"
          >
            <View>
              {/* Table Column Headers */}
              <View
                style={[
                  styles.tableRow,
                  {
                    backgroundColor: colors.surfaceSubtle,
                    borderBottomColor: colors.border,
                    borderBottomWidth: 1,
                  },
                ]}
              >
                {preview.columns.map((col, idx) => (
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

              {/* Table Rows */}
              {preview.rows.map((row, rIdx) => (
                <View
                  key={rIdx}
                  style={[
                    styles.tableRow,
                    {
                      borderBottomColor: colors.border,
                      borderBottomWidth: rIdx < preview.rows.length - 1 ? 1 : 0,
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
                      {formatMetric(preview.columns[cIdx], val)}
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
            {t.data.noPreviewRows}
          </Text>
        )}
      </Card>

      {/* Stats Section */}
      {stats && (
        <Card style={styles.card}>
          <Text
            style={[
              typography.body,
              { color: colors.text, fontWeight: "700", marginBottom: spacing.xs },
            ]}
          >
            {t.data.columnStatistics}
          </Text>

          <ScrollView horizontal showsHorizontalScrollIndicator={true}>
            <View>
              <View
                style={[
                  styles.tableRow,
                  {
                    backgroundColor: colors.surfaceSubtle,
                    borderBottomColor: colors.border,
                    borderBottomWidth: 1,
                  },
                ]}
              >
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colColumn}</Text>
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colType}</Text>
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colNulls}</Text>
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colUnique}</Text>
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colMin}</Text>
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colMax}</Text>
                <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colMean}</Text>
              </View>

              {stats.columns.map((c, idx) => (
                <View
                  key={idx}
                  style={[
                    styles.tableRow,
                    {
                      borderBottomColor: colors.border,
                      borderBottomWidth: idx < stats.columns.length - 1 ? 1 : 0,
                    },
                  ]}
                >
                  <Text style={[styles.tableCell, typography.caption, { color: colors.text, fontWeight: "600" }]}>{c.name}</Text>
                  <Text style={[styles.tableCell, typography.caption, { color: colors.textSecondary }]}>{c.dtype}</Text>
                  <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{c.nulls}</Text>
                  <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{c.unique ?? "-"}</Text>
                  <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("min", c.min)}</Text>
                  <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("max", c.max)}</Text>
                  <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("mean", c.mean)}</Text>
                </View>
              ))}
            </View>
          </ScrollView>

          {/* Per-Symbol Stats if present */}
          {stats.per_symbol && stats.per_symbol.length > 0 && (
            <View style={{ marginTop: spacing.md }}>
              <Text
                style={[
                  typography.body,
                  { color: colors.text, fontWeight: "700", marginBottom: spacing.xs },
                ]}
              >
                {t.data.perSymbolSummary}
              </Text>

              <ScrollView horizontal showsHorizontalScrollIndicator={true}>
                <View>
                  <View
                    style={[
                      styles.tableRow,
                      {
                        backgroundColor: colors.surfaceSubtle,
                        borderBottomColor: colors.border,
                        borderBottomWidth: 1,
                      },
                    ]}
                  >
                    <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colSymbol}</Text>
                    <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colRows}</Text>
                    <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colTotalReturn}</Text>
                    <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colMaxDd}</Text>
                    <Text style={[styles.tableCell, typography.caption, { fontWeight: "700", color: colors.textSecondary }]}>{t.data.colMeanVol}</Text>
                  </View>

                  {stats.per_symbol.map((s, idx) => (
                    <View
                      key={idx}
                      style={[
                        styles.tableRow,
                        {
                          borderBottomColor: colors.border,
                          borderBottomWidth: idx < stats.per_symbol.length - 1 ? 1 : 0,
                        },
                      ]}
                    >
                      <Text style={[styles.tableCell, typography.caption, { color: colors.text, fontWeight: "600" }]}>{s.symbol}</Text>
                      <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatCount(s.rows)}</Text>
                      <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("total_return", s.total_return)}</Text>
                      <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("max_drawdown", s.max_drawdown)}</Text>
                      <Text style={[styles.tableCell, typography.caption, { color: colors.text }]}>{formatMetric("trades", s.mean_volume)}</Text>
                    </View>
                  ))}
                </View>
              </ScrollView>
            </View>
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
  card: {
    padding: 16,
    marginBottom: 12,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  symbolFilterScroll: {
    flexDirection: "row",
    paddingVertical: 8,
  },
  symChip: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 14,
    borderWidth: 1,
    marginRight: 6,
  },
  tableScroll: {
    marginTop: 8,
  },
  tableRow: {
    flexDirection: "row",
    paddingVertical: 8,
  },
  tableCell: {
    width: 95,
    paddingHorizontal: 4,
  },
});
