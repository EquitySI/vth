import React, { useCallback, useState } from "react";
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
import { useConnection } from "../../connection/provider";
import { Badge } from "../../components/Badge";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { EmptyState } from "../../components/EmptyState";
import { argv } from "../../api/argv";
import type { Dataset } from "../../api/types";
import { formatCount, formatTime } from "../runs/format";

export function DatasetsScreen() {
  const router = useRouter();
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { transport } = useConnection();

  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const fetchDatasets = useCallback(async () => {
    if (!transport) return;
    try {
      setError(null);
      const res = await transport.run(argv.dataList());
      if (res.ok && res.data) {
        const items = ((res.data as any).items || []) as Dataset[];
        setDatasets(items);
      } else if (res.error) {
        setError(res.error.message || "Failed to load datasets");
      }
    } catch (err: any) {
      setError(err.message || "Failed to load datasets");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport]);

  useFocusEffect(
    useCallback(() => {
      void fetchDatasets();
    }, [fetchDatasets])
  );

  const onRefresh = useCallback(() => {
    setRefreshing(true);
    void fetchDatasets();
  }, [fetchDatasets]);

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]}>
      {loading && datasets.length === 0 ? (
        <Loading title="Loading datasets..." />
      ) : error ? (
        <ErrorState message={error} onRetry={fetchDatasets} />
      ) : datasets.length === 0 ? (
        <EmptyState title="No datasets in this home." testID="datasets-empty" />
      ) : (
        <FlatList
          data={datasets}
          keyExtractor={(item) => item.id}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} />
          }
          contentContainerStyle={{ padding: spacing.md }}
          renderItem={({ item }) => {
            const symCount = item.symbols ? item.symbols.length : 0;
            const dateRange =
              item.start && item.end
                ? `${formatTime(item.start)} → ${formatTime(item.end)}`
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
                onPress={() => router.push(`/datasets/${item.id}` as any)}
                activeOpacity={0.7}
                accessibilityRole="button"
                accessibilityLabel={`Dataset ${item.id}`}
                testID={`dataset-item-${item.id}`}
              >
                <View style={styles.cardHeader}>
                  <View style={{ flex: 1 }}>
                    <Text
                      style={[
                        typography.heading,
                        { color: colors.text, fontWeight: "700" },
                      ]}
                    >
                      {item.id}
                    </Text>
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary, marginTop: 2 },
                      ]}
                    >
                      {item.interval || "Unknown interval"} • {symCount} symbols
                    </Text>
                  </View>

                  <View style={styles.headerRight}>
                    {!item.valid && (
                      <Badge label="invalid" color="red" testID="badge-invalid" />
                    )}
                    <Text
                      style={[styles.arrow, { color: colors.textSecondary }]}
                    >
                      ›
                    </Text>
                  </View>
                </View>

                <View style={[styles.cardFooter, { marginTop: spacing.sm }]}>
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.textSecondary },
                    ]}
                  >
                    Range: {dateRange}
                  </Text>
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.text, fontWeight: "600" },
                    ]}
                  >
                    Rows: {formatCount(item.rows)}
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
  headerRight: {
    flexDirection: "row",
    alignItems: "center",
  },
  arrow: {
    fontSize: 20,
    fontWeight: "600",
    marginLeft: 8,
  },
  cardFooter: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
});
