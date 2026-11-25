import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  FlatList,
  TouchableOpacity,
  StyleSheet,
  RefreshControl,
} from "react-native";
import { useRouter, useFocusEffect } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { Badge } from "../../components/Badge";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { EmptyState } from "../../components/EmptyState";
import { argv } from "../../api/argv";
import type { LibraryRow } from "../../api/types";
import { formatPercent, formatRatio } from "../runs/format";

export function AlphasScreen() {
  const router = useRouter();
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();

  const [alphas, setAlphas] = useState<LibraryRow[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const fetchAlphas = useCallback(async () => {
    if (!transport) return;
    try {
      setError(null);
      const res = await transport.run(argv.alphasLibrary());
      if (res.ok && res.data) {
        const items = ((res.data as any).items || []) as LibraryRow[];
        setAlphas(items);
      } else if (res.error) {
        setError(res.error.message || tRef.current.alphas.failedToLoadAlphas);
      }
    } catch (err: any) {
      setError(err.message || tRef.current.alphas.failedToLoadAlphas);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport]);

  useFocusEffect(
    useCallback(() => {
      void fetchAlphas();
    }, [fetchAlphas])
  );

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    void fetchAlphas();
  }, [fetchAlphas]);

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      {loading && alphas.length === 0 ? (
        <Loading title={t.alphas.loadingAlphas} />
      ) : error ? (
        <ErrorState message={error} onRetry={fetchAlphas} />
      ) : alphas.length === 0 ? (
        <EmptyState title={t.alphas.noAlphas} testID="alphas-empty" />
      ) : (
        <FlatList
          data={alphas}
          keyExtractor={(item) => item.name}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} />
          }
          contentContainerStyle={{ padding: spacing.md }}
          renderItem={({ item }) => {
            const totRet =
              typeof item.metrics?.total_return === "number"
                ? formatPercent(item.metrics.total_return, true)
                : "-";
            const sharpe =
              typeof item.best_sharpe === "number"
                ? formatRatio(item.best_sharpe)
                : "-";

            return (
              <TouchableOpacity
                style={[
                  styles.card,
                  {
                    backgroundColor: colors.surface,
                    borderColor: colors.border,
                    minHeight: minTouchTarget,
                    padding: spacing.md,
                    marginBottom: spacing.sm,
                  },
                ]}
                onPress={() => router.push(`/alphas/${item.name}` as any)}
                activeOpacity={0.7}
                accessibilityRole="button"
                accessibilityLabel={`Alpha ${item.name}`}
                testID={`alpha-item-${item.name}`}
              >
                <View style={styles.cardHeader}>
                  <View style={{ flex: 1 }}>
                    <Text
                      style={[
                        typography.heading,
                        { color: colors.text, fontWeight: "700" },
                      ]}
                    >
                      {item.name}
                    </Text>
                    {item.description ? (
                      <Text
                        style={[
                          typography.caption,
                          { color: colors.textSecondary, marginTop: 2 },
                        ]}
                        numberOfLines={2}
                      >
                        {item.description}
                      </Text>
                    ) : null}
                  </View>
                  <Text style={[styles.arrow, { color: colors.textSecondary }]}>
                    ›
                  </Text>
                </View>

                {/* Import error badge & text */}
                {item.error && (
                  <View style={[styles.errorRow, { marginTop: spacing.sm }]}>
                    <Badge label={t.alphas.importError} color="red" />
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.danger, marginLeft: spacing.xs, flex: 1 },
                      ]}
                      numberOfLines={2}
                    >
                      {item.error}
                    </Text>
                  </View>
                )}

                {/* Stats Footer */}
                <View style={[styles.statsRow, { marginTop: spacing.sm }]}>
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.textSecondary },
                    ]}
                  >
                    {t.alphas.runsCount(item.runs, item.succeeded)}
                  </Text>
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.text, fontWeight: "600" },
                    ]}
                  >
                    {t.alphas.returnSharpe(totRet, sharpe)}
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
  card: {
    borderRadius: 8,
    borderWidth: 1,
  },
  cardHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  arrow: {
    fontSize: 20,
    fontWeight: "600",
    marginLeft: 8,
  },
  errorRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  statsRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
});
