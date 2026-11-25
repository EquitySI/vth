import React, { useCallback, useEffect, useState } from "react";
import {
  FlatList,
  RefreshControl,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import type { ConnectorAccount, ConnectorSnapshot } from "../../api/types";
import { Badge } from "../../components/Badge";
import { Banner } from "../../components/Banner";
import { Card } from "../../components/Card";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { Loading } from "../../components/Loading";
import { useConnection } from "../../connection/provider";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { formatMoney, formatTime } from "../runs/format";
import { getAccount, listAccounts } from "./api";
import { errorLine, errorView } from "./errors";
import {
  accountStatus,
  environmentColor,
  isSnapshotStale,
} from "./status";

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

export interface ConnectorsScreenProps {
  onOpenAccount: (account: ConnectorAccount) => void;
}

export function ConnectorsScreen({ onOpenAccount }: ConnectorsScreenProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const connection = useSafeConnection();
  const transport = connection?.transport ?? null;

  const [accounts, setAccounts] = useState<ConnectorAccount[] | null>(null);
  const [snapshots, setSnapshots] = useState<Record<string, ConnectorSnapshot>>({});
  const [snapshotErrors, setSnapshotErrors] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    if (!transport) {
      return;
    }
    try {
      const listed = await listAccounts(transport);
      setAccounts(listed);
      setError(null);

      const results = await Promise.allSettled(
        listed.map((account) => getAccount(transport, account.key))
      );
      const nextSnapshots: Record<string, ConnectorSnapshot> = {};
      const nextErrors: Record<string, unknown> = {};
      listed.forEach((account, index) => {
        const result = results[index];
        if (result.status === "fulfilled") {
          nextSnapshots[account.key] = result.value;
        } else {
          nextErrors[account.key] = result.reason;
        }
      });
      setSnapshots(nextSnapshots);
      setSnapshotErrors(nextErrors);
    } catch (err) {
      // Keep the accounts already shown; the banner carries the failure.
      setError(err);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [transport]);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        void load();
      }
    });
    return () => {
      active = false;
    };
  }, [load]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    await load();
  }, [load]);

  const connectionPending = !connection || connection.state === "checking";

  const localizeStatus = (label: string) => {
    switch (label) {
      case "Halted":
        return t.connectors.statusHalted;
      case "Auth pending":
        return t.connectors.statusAuthPending;
      case "Authenticated":
        return t.connectors.statusAuthenticated;
      case "Not authenticated":
        return t.connectors.statusNotAuthenticated;
      default:
        return label;
    }
  };

  if (loading && accounts === null && (connectionPending || transport)) {
    return (
      <View
        style={[styles.center, { backgroundColor: colors.background }]}
        testID="connectors-loading"
      >
        <Loading title={t.connectors.loadingAccounts} />
      </View>
    );
  }

  if (!transport) {
    return (
      <View
        style={[styles.center, { backgroundColor: colors.background }]}
        testID="connectors-unpaired"
      >
        <EmptyState
          title={t.connectors.unpairedTitle}
          description={t.connectors.unpairedDescription}
        />
      </View>
    );
  }

  if (error && accounts === null) {
    const view = errorView(error);
    return (
      <View
        style={[styles.center, { backgroundColor: colors.background }]}
        testID="connectors-error"
      >
        <ErrorState
          message={view.message}
          problems={view.problems}
          onRetry={() => {
            setLoading(true);
            setError(null);
            void load();
          }}
        />
      </View>
    );
  }

  return (
    <View
      style={[styles.container, { backgroundColor: colors.background }]}
      testID="connectors-screen"
    >
      <View style={{ padding: spacing.md, paddingBottom: 0 }}>
        <Text style={[typography.title, { color: colors.text }]}>{t.connectors.title}</Text>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          {t.connectors.subtitle}
        </Text>
      </View>

      {error ? (
        <View style={{ paddingHorizontal: spacing.md, marginTop: spacing.sm }}>
          <Banner
            testID="connectors-list-error"
            type="error"
            message={errorLine(error)}
          />
        </View>
      ) : null}

      <FlatList
        testID="connectors-list"
        data={accounts ?? []}
        keyExtractor={(account) => account.key}
        contentContainerStyle={{
          padding: spacing.md,
          flexGrow: 1,
        }}
        refreshControl={
          <RefreshControl
            testID="connectors-refresh"
            refreshing={refreshing}
            onRefresh={refresh}
            tintColor={colors.primary}
          />
        }
        ListEmptyComponent={
          <View testID="connectors-empty">
            <EmptyState
              title={t.connectors.noAccountsTitle}
              description={t.connectors.noAccountsDescription}
            />
          </View>
        }
        renderItem={({ item }) => {
          const snapshot = snapshots[item.key];
          const snapshotError = snapshotErrors[item.key];
          const status = accountStatus(item);
          const stale = isSnapshotStale(snapshot?.at);
          const statusText = localizeStatus(status.label);
          return (
            <TouchableOpacity
              testID={`connector-card-${item.key}`}
              accessibilityRole="button"
              accessibilityLabel={`${item.key}, ${item.environment}, ${statusText}`}
              activeOpacity={0.7}
              onPress={() => onOpenAccount(item)}
            >
              <Card>
                <View style={styles.cardHeader}>
                  <View style={{ flex: 1 }}>
                    <Text
                      style={[
                        typography.heading,
                        { color: colors.text, fontWeight: "700" },
                      ]}
                    >
                      {item.connector}
                    </Text>
                    <Text style={[typography.caption, { color: colors.textSecondary }]}>
                      {item.account}
                    </Text>
                  </View>
                  <Badge
                    label={item.environment}
                    color={environmentColor(item.environment)}
                    testID={`account-env-${item.key}`}
                  />
                </View>

                <View style={[styles.badgeRow, { marginTop: spacing.sm }]}>
                  <Badge
                    label={statusText}
                    color={status.color}
                    testID={`account-status-${item.key}`}
                  />
                  {item.live_enabled ? (
                    <View style={{ marginLeft: spacing.sm }}>
                      <Badge label={t.connectors.liveEnabled} color="amber" />
                    </View>
                  ) : null}
                </View>

                <View style={[styles.metricsRow, { marginTop: spacing.sm }]}>
                  <View style={styles.metricCell}>
                    <Text style={[typography.caption, { color: colors.textSecondary }]}>
                      {t.connectors.equity}{snapshot ? ` (${snapshot.currency})` : ""}
                    </Text>
                    <Text
                      testID={`account-equity-${item.key}`}
                      style={[
                        typography.body,
                        { color: colors.text, fontWeight: "600" },
                      ]}
                    >
                      {snapshot ? formatMoney(Number(snapshot.equity)) : "—"}
                    </Text>
                  </View>
                  <View style={styles.metricCell}>
                    <Text style={[typography.caption, { color: colors.textSecondary }]}>
                      {t.connectors.cash}{snapshot ? ` (${snapshot.currency})` : ""}
                    </Text>
                    <Text
                      testID={`account-cash-${item.key}`}
                      style={[
                        typography.body,
                        { color: colors.text, fontWeight: "600" },
                      ]}
                    >
                      {snapshot ? formatMoney(Number(snapshot.cash)) : "—"}
                    </Text>
                  </View>
                </View>

                {snapshot ? (
                  <Text
                    style={[
                      typography.caption,
                      { color: colors.textSecondary, marginTop: spacing.xs },
                    ]}
                  >
                    {t.connectors.snapshotAt(formatTime(snapshot.at))}
                  </Text>
                ) : null}

                {stale ? (
                  <View style={{ marginTop: spacing.sm }}>
                    <Badge
                      label={t.connectors.snapshotAt(formatTime(snapshot?.at))}
                      subtitle={t.connectors.snapshotStaleSubtitle}
                      color="amber"
                      testID={`account-stale-${item.key}`}
                    />
                  </View>
                ) : null}

                {!snapshot && snapshotError ? (
                  <Text
                    testID={`account-snapshot-error-${item.key}`}
                    style={[
                      typography.caption,
                      { color: colors.danger, marginTop: spacing.sm },
                    ]}
                  >
                    {t.connectors.snapshotUnavailable(errorView(snapshotError).message)}
                  </Text>
                ) : null}
              </Card>
            </TouchableOpacity>
          );
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  center: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  cardHeader: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  badgeRow: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  metricsRow: {
    flexDirection: "row",
  },
  metricCell: {
    flex: 1,
  },
});
