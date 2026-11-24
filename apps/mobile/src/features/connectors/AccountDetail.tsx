import React, { useCallback, useEffect, useState } from "react";
import {
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import type {
  ConnectorAccount,
  ConnectorFill,
  ConnectorOrders,
  ConnectorSnapshot,
} from "../../api/types";
import { Badge } from "../../components/Badge";
import { Banner } from "../../components/Banner";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { ErrorState } from "../../components/ErrorState";
import { Loading } from "../../components/Loading";
import { useConnection } from "../../connection/provider";
import { useTheme } from "../../theme/ThemeProvider";
import { formatMoney, formatTime } from "../runs/format";
import { getAccount, getOrders } from "./api";
import { errorLine, errorView } from "./errors";
import { FillsNotice } from "./FillsNotice";
import {
  accountStatus,
  environmentColor,
  isSnapshotStale,
} from "./status";

/** The detail shows this many recent fills; the PC keeps the full history. */
export const RECENT_FILLS_LIMIT = 20;

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

export interface AccountDetailProps {
  account: ConnectorAccount;
  onBack: () => void;
}

export function AccountDetail({ account, onBack }: AccountDetailProps) {
  const { colors, typography, spacing } = useTheme();
  const connection = useSafeConnection();
  const transport = connection?.transport ?? null;

  const [snapshot, setSnapshot] = useState<ConnectorSnapshot | null>(null);
  const [orders, setOrders] = useState<ConnectorOrders | null>(null);
  const [fills, setFills] = useState<ConnectorFill[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [snapshotError, setSnapshotError] = useState<unknown>(null);
  const [ordersError, setOrdersError] = useState<unknown>(null);

  const load = useCallback(async () => {
    if (!transport) {
      return;
    }
    const [snap, ord] = await Promise.allSettled([
      getAccount(transport, account.key),
      getOrders(transport, account.key, true),
    ]);
    if (snap.status === "fulfilled") {
      setSnapshot(snap.value);
      setSnapshotError(null);
    } else {
      setSnapshotError(snap.reason);
    }
    if (ord.status === "fulfilled") {
      setOrders(ord.value);
      setOrdersError(null);
    } else {
      setOrdersError(ord.reason);
    }
    setLoading(false);
  }, [transport, account.key]);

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
    try {
      await load();
    } finally {
      setRefreshing(false);
    }
  }, [load]);

  const handleFills = useCallback((page: ConnectorFill[]) => {
    if (page.length === 0) return;
    setFills((prev) => {
      const seen = new Set(prev.map((fill) => fill.fill_id));
      const fresh = page.filter((fill) => !seen.has(fill.fill_id));
      if (fresh.length === 0) return prev;
      return [...fresh.slice().reverse(), ...prev].slice(0, RECENT_FILLS_LIMIT);
    });
  }, []);

  const status = accountStatus(account);
  const stale = isSnapshotStale(snapshot?.at);

  const header = (
    <View style={{ padding: spacing.md, paddingBottom: 0 }}>
      <View style={styles.headerRow}>
        <Button
          title="Back"
          variant="outline"
          onPress={onBack}
          testID="account-back"
          style={{ minHeight: 36, paddingHorizontal: spacing.sm }}
          textStyle={{ fontSize: 13 }}
        />
        <View style={{ flex: 1, marginLeft: spacing.sm }}>
          <Text
            style={[typography.heading, { color: colors.text, fontWeight: "700" }]}
            numberOfLines={1}
          >
            {account.key}
          </Text>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {account.connector} · {account.account}
          </Text>
        </View>
      </View>
      <View style={[styles.badgeRow, { marginTop: spacing.sm }]}>
        <View style={{ marginRight: spacing.sm }}>
          <Badge
            label={account.environment}
            color={environmentColor(account.environment)}
            testID="account-environment"
          />
        </View>
        <Badge label={status.label} color={status.color} testID="account-status" />
      </View>
    </View>
  );

  const connectionPending = !connection || connection.state === "checking";

  if (!snapshot && (connectionPending || (loading && !snapshotError))) {
    return (
      <View style={styles.container} testID="account-detail-loading">
        {header}
        <Loading title="Loading account..." />
      </View>
    );
  }

  if (!snapshot) {
    const view = snapshotError
      ? errorView(snapshotError)
      : { message: "This phone is not paired with the PC", problems: [] as string[] };
    return (
      <View
        style={[styles.container, { backgroundColor: colors.background }]}
        testID="account-detail-error"
      >
        {header}
        <ErrorState
          message={view.message}
          problems={view.problems}
          onRetry={
            snapshotError
              ? () => {
                  setLoading(true);
                  setSnapshotError(null);
                  void load();
                }
              : undefined
          }
        />
      </View>
    );
  }

  return (
    <View
      style={[styles.container, { backgroundColor: colors.background }]}
      testID="account-detail"
    >
      {header}
      <ScrollView
        testID="account-detail-scroll"
        contentContainerStyle={{ padding: spacing.md, paddingBottom: spacing.xl }}
        refreshControl={
          <RefreshControl
            testID="account-detail-refresh"
            refreshing={refreshing}
            onRefresh={refresh}
            tintColor={colors.primary}
          />
        }
      >
        <FillsNotice
          transport={transport}
          accountKey={account.key}
          onFills={handleFills}
        />

        {snapshotError ? (
          <View style={{ marginTop: spacing.sm }}>
            <Banner
              testID="account-snapshot-error"
              type="error"
              message={errorLine(snapshotError)}
            />
          </View>
        ) : null}

        <Card style={styles.card} testID="account-snapshot-card">
          <View style={styles.cardHeader}>
            <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
              Snapshot
            </Text>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {snapshot.currency}
            </Text>
          </View>
          <View style={styles.metricsRow}>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Equity
              </Text>
              <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
                {formatMoney(Number(snapshot.equity))}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Cash
              </Text>
              <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
                {formatMoney(Number(snapshot.cash))}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Buying power
              </Text>
              <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
                {formatMoney(Number(snapshot.buying_power))}
              </Text>
            </View>
          </View>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginTop: spacing.sm },
            ]}
          >
            {snapshot.environment} · {formatTime(snapshot.at)}
          </Text>
          {stale ? (
            <View style={{ marginTop: spacing.sm }}>
              <Badge
                label={`Snapshot ${formatTime(snapshot.at)}`}
                subtitle="the PC has not refreshed it recently"
                color="amber"
                testID="account-stale"
              />
            </View>
          ) : null}
        </Card>

        <Card style={styles.card} testID="account-positions-card">
          <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
            Positions
          </Text>
          {snapshot.positions.length === 0 ? (
            <Text
              testID="account-no-positions"
              style={[typography.body, { color: colors.textSecondary, marginTop: spacing.sm }]}
            >
              No open positions
            </Text>
          ) : (
            snapshot.positions.map((position) => (
              <View
                key={position.symbol}
                testID={`position-${position.symbol}`}
                style={[styles.row, { borderTopColor: colors.border, marginTop: spacing.sm }]}
              >
                <View style={{ flex: 1 }}>
                  <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                    {position.symbol}
                  </Text>
                  <Text style={[typography.caption, { color: colors.textSecondary }]}>
                    {position.qty} @ {formatMoney(Number(position.avg_price))}
                  </Text>
                </View>
                <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                  {formatMoney(Number(position.market_value))}
                </Text>
              </View>
            ))
          )}
        </Card>

        <Card style={styles.card} testID="account-orders-card">
          <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
            Open orders
          </Text>
          {ordersError ? (
            <Text
              testID="account-orders-error"
              style={[typography.caption, { color: colors.danger, marginTop: spacing.sm }]}
            >
              {errorLine(ordersError)}
            </Text>
          ) : null}
          {!orders || orders.open_orders.length === 0 ? (
            ordersError ? null : (
              <Text
                testID="account-no-orders"
                style={[typography.body, { color: colors.textSecondary, marginTop: spacing.sm }]}
              >
                No open orders
              </Text>
            )
          ) : (
            orders.open_orders.map((order) => (
              <View
                key={order.client_order_id}
                testID={`order-${order.client_order_id}`}
                style={[styles.row, { borderTopColor: colors.border, marginTop: spacing.sm }]}
              >
                <View style={{ flex: 1 }}>
                  <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                    {order.side} {order.qty} {order.symbol}
                  </Text>
                  <Text style={[typography.caption, { color: colors.textSecondary }]}>
                    {order.type}
                    {order.limit_price ? ` @ ${formatMoney(Number(order.limit_price))}` : ""}
                    {" · "}
                    {order.filled_qty} filled
                    {" · "}
                    {formatTime(order.updated_at)}
                  </Text>
                </View>
                <Badge
                  label={order.status}
                  color={
                    order.status === "FILLED"
                      ? "green"
                      : order.status === "REJECTED" || order.status === "CANCELED"
                      ? "red"
                      : "amber"
                  }
                />
              </View>
            ))
          )}
        </Card>

        <Card style={styles.card} testID="account-fills-card">
          <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
            Recent fills
          </Text>
          {fills.length === 0 ? (
            <Text
              testID="account-no-fills"
              style={[typography.body, { color: colors.textSecondary, marginTop: spacing.sm }]}
            >
              No recent fills
            </Text>
          ) : (
            fills.map((fill) => (
              <View
                key={fill.fill_id}
                testID={`fill-${fill.fill_id}`}
                style={[styles.row, { borderTopColor: colors.border, marginTop: spacing.sm }]}
              >
                <View style={{ flex: 1 }}>
                  <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                    {fill.side} {fill.qty} {fill.symbol}
                  </Text>
                  <Text style={[typography.caption, { color: colors.textSecondary }]}>
                    @ {formatMoney(Number(fill.price))} · fee{" "}
                    {formatMoney(Number(fill.fee))} {fill.fee_currency} ·{" "}
                    {formatTime(fill.at)}
                  </Text>
                </View>
              </View>
            ))
          )}
        </Card>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  badgeRow: {
    flexDirection: "row",
    alignItems: "flex-start",
  },
  card: {
    marginVertical: 6,
  },
  cardHeader: {
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
  },
  metricsRow: {
    flexDirection: "row",
    marginTop: 8,
  },
  metricCell: {
    flex: 1,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    borderTopWidth: 1,
    paddingTop: 8,
  },
});
