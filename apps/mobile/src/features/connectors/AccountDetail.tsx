import React, { useCallback, useEffect, useReducer, useRef, useState } from "react";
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
import { useI18n } from "../../i18n";
import { formatMoney, formatTime } from "../runs/format";
import { getAccount, getOrders, haltAccount } from "./api";
import { errorLine, errorView } from "./errors";
import { FillsNotice } from "./FillsNotice";
import { HaltSheet, IDLE_HALT, haltReducer } from "./HaltSheet";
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
  const { t } = useI18n();
  const connection = useSafeConnection();
  const transport = connection?.transport ?? null;

  const [snapshot, setSnapshot] = useState<ConnectorSnapshot | null>(null);
  const [orders, setOrders] = useState<ConnectorOrders | null>(null);
  const [fills, setFills] = useState<ConnectorFill[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [snapshotError, setSnapshotError] = useState<unknown>(null);
  const [ordersError, setOrdersError] = useState<unknown>(null);

  // The halt (Spec 30 section 13.2): the account as the PC last reported it, after a confirmed halt.
  const [haltedView, setHaltedView] = useState<ConnectorAccount | null>(null);
  const [halt, dispatchHalt] = useReducer(haltReducer, IDLE_HALT);
  const haltInFlight = useRef(false);
  const current = haltedView?.key === account.key ? haltedView : account;
  const deviceName = connection?.pairing?.deviceName ?? "";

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

  const askHalt = useCallback(() => {
    dispatchHalt({ type: "ask", key: account.key });
  }, [account.key]);

  // One confirmation sends one call: the ref closes the gap before the screen draws "Halting...".
  const confirmHalt = useCallback(async () => {
    if (haltInFlight.current || (halt.phase !== "asking" && halt.phase !== "failed")) {
      return;
    }
    haltInFlight.current = true;
    dispatchHalt({ type: "send" });
    try {
      if (!transport) {
        dispatchHalt({
          type: "failed",
          error: { message: t.connectors.unpairedAccountError, problems: [] },
        });
        return;
      }
      const change = await haltAccount(transport, account.key, deviceName);
      if (change.account) {
        setHaltedView(change.account);
      }
      dispatchHalt({ type: "done" });
    } catch (error) {
      dispatchHalt({ type: "failed", error: errorView(error) });
    } finally {
      haltInFlight.current = false;
    }
  }, [halt.phase, transport, account.key, deviceName, t]);

  const status = accountStatus(current);
  const statusLabelText =
    status.label === "Halted"
      ? t.connectors.statusHalted
      : status.label === "Auth pending"
      ? t.connectors.statusAuthPending
      : status.label === "Authenticated"
      ? t.connectors.statusAuthenticated
      : status.label === "Not authenticated"
      ? t.connectors.statusNotAuthenticated
      : status.label;
  const stale = isSnapshotStale(snapshot?.at);

  const header = (
    <View style={{ padding: spacing.md, paddingBottom: 0 }}>
      <View style={styles.headerRow}>
        <Button
          title={t.common.back}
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
        <Badge label={statusLabelText} color={status.color} testID="account-status" />
      </View>
      {current.halted ? (
        <View style={{ marginTop: spacing.sm }} testID="account-halted-note">
          <Text style={[typography.caption, { color: colors.text, fontWeight: "600" }]}>
            {t.connectors.haltedNote}
          </Text>
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            {t.connectors.haltedResumeAtPc(account.key)}
          </Text>
        </View>
      ) : (
        <View style={{ marginTop: spacing.sm }}>
          <Button
            title={
              halt.phase === "sending" ? t.connectors.haltingButton : t.connectors.haltButton
            }
            variant="danger"
            disabled={halt.phase === "sending"}
            onPress={askHalt}
            testID="halt-button"
          />
          {current.session.present ? null : (
            <Text
              style={[typography.caption, { color: colors.textSecondary, marginTop: spacing.xs }]}
            >
              {t.connectors.haltNoSession}
            </Text>
          )}
          <Text style={[typography.caption, { color: colors.textSecondary, marginTop: spacing.xs }]}>
            {t.connectors.haltAtPcOnly}
          </Text>
        </View>
      )}
      <HaltSheet
        model={halt}
        account={current}
        onCancel={() => dispatchHalt({ type: "cancel" })}
        onConfirm={() => void confirmHalt()}
      />
    </View>
  );

  const connectionPending = !connection || connection.state === "checking";

  if (!snapshot && (connectionPending || (loading && !snapshotError))) {
    return (
      <View style={styles.container} testID="account-detail-loading">
        {header}
        <Loading title={t.connectors.loadingAccount} />
      </View>
    );
  }

  if (!snapshot) {
    const view = snapshotError
      ? errorView(snapshotError)
      : { message: t.connectors.unpairedAccountError, problems: [] as string[] };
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
              {t.connectors.snapshotTitle}
            </Text>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {snapshot.currency}
            </Text>
          </View>
          <View style={styles.metricsRow}>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                {t.connectors.equity}
              </Text>
              <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
                {formatMoney(Number(snapshot.equity))}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                {t.connectors.cash}
              </Text>
              <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
                {formatMoney(Number(snapshot.cash))}
              </Text>
            </View>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                {t.connectors.buyingPower}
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
                label={t.connectors.snapshotAt(formatTime(snapshot.at))}
                subtitle={t.connectors.snapshotStaleSubtitle}
                color="amber"
                testID="account-stale"
              />
            </View>
          ) : null}
        </Card>

        <Card style={styles.card} testID="account-positions-card">
          <Text style={[typography.heading, { color: colors.text, fontWeight: "700" }]}>
            {t.connectors.positionsTitle}
          </Text>
          {snapshot.positions.length === 0 ? (
            <Text
              testID="account-no-positions"
              style={[typography.body, { color: colors.textSecondary, marginTop: spacing.sm }]}
            >
              {t.connectors.noOpenPositions}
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
            {t.connectors.openOrdersTitle}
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
                {t.connectors.noOpenOrders}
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
                    {t.connectors.filledQty(String(order.filled_qty))}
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
            {t.connectors.recentFillsTitle}
          </Text>
          {fills.length === 0 ? (
            <Text
              testID="account-no-fills"
              style={[typography.body, { color: colors.textSecondary, marginTop: spacing.sm }]}
            >
              {t.connectors.noRecentFills}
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
                    @ {formatMoney(Number(fill.price))} · {t.connectors.feeWord}{" "}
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
