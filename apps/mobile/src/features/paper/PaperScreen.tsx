import React, { useState, useCallback } from "react";
import {
  View,
  Text,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
} from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Loading";
import { EmptyState } from "../../components/EmptyState";
import { ErrorState } from "../../components/ErrorState";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type {
  PaperStatus,
  PaperTable,
  PaperPosition,
} from "../../api/types";
import {
  formatMoney,
  formatPercent,
  formatCount,
  formatTime,
} from "../runs/format";
import { isPaperStale } from "./stale";
import { usePollChain } from "./polling";
import { EquityChart } from "./EquityChart";

type TableTab = "fills" | "decisions" | "events";

type ConfirmActionType = "pause" | "resume" | "stop" | "stop_flatten";

interface ConfirmDialogState {
  action: ConfirmActionType;
  title: string;
  message: string;
  confirmText: string;
  isDestructive?: boolean;
}

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

export function PaperScreen() {
  const { colors, typography, spacing } = useTheme();
  const connection = useSafeConnection();
  const transport = connection?.transport || null;

  const [status, setStatus] = useState<PaperStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [noSession, setNoSession] = useState(false);
  const [error, setError] = useState<{
    message: string;
    problems?: string[];
    isForbidden?: boolean;
  } | null>(null);

  // Table tabs state
  const [selectedTab, setSelectedTab] = useState<TableTab>("fills");
  const [tableData, setTableData] = useState<PaperTable | null>(null);
  const [equityTable, setEquityTable] = useState<PaperTable | null>(null);

  // Control confirmation
  const [confirmDialog, setConfirmDialog] =
    useState<ConfirmDialogState | null>(null);
  const [actionInFlight, setActionInFlight] = useState(false);

  // 1. Fetch paper status
  const fetchStatus = useCallback(async () => {
    if (!transport) return;
    try {
      const res = await transport.run(argv.paperStatus());
      if (res.ok && res.data) {
        setStatus(res.data as PaperStatus);
        setNoSession(false);
        setError(null);
      } else if (res.error?.code === "PAPER_ERROR") {
        setNoSession(true);
        setStatus(null);
        setError(null);
      } else if (res.error?.code === "FORBIDDEN_COMMAND") {
        setError({
          message: "Not available from the phone",
          problems: ["paper status"],
          isForbidden: true,
        });
      } else {
        setError({
          message: res.error?.message || "Failed to fetch paper status",
          problems: res.error?.details?.problems as string[],
        });
      }
    } catch (err: any) {
      if (err.kind === "FORBIDDEN_COMMAND" || err.message?.includes("Forbidden")) {
        setError({
          message: "Not available from the phone",
          problems: ["paper status"],
          isForbidden: true,
        });
      } else if (err.code === "PAPER_ERROR") {
        setNoSession(true);
        setStatus(null);
        setError(null);
      } else {
        setError({ message: err.message || "Network error" });
      }
    } finally {
      setLoading(false);
    }
  }, [transport]);

  // 2. Fetch selected table (fills, decisions, events)
  const fetchTable = useCallback(
    async (tabToFetch: TableTab = selectedTab) => {
      if (!transport || noSession || !status) return;
      try {
        const res = await transport.run(argv.paperTable(tabToFetch, 50));
        if (res.ok && res.data) {
          setTableData(res.data as PaperTable);
        }
      } catch {
        // Table errors don't blank the screen
      }
    },
    [transport, noSession, status, selectedTab]
  );

  // 3. Fetch equity chart table
  const fetchEquityChart = useCallback(async () => {
    if (!transport || noSession || !status) return;
    try {
      const res = await transport.run(argv.paperEquityTable(300));
      if (res.ok && res.data) {
        setEquityTable(res.data as PaperTable);
      }
    } catch {
      // Equity chart error ignored
    }
  }, [transport, noSession, status]);

  // Polling schedules per Spec 30 Section 6.10.8:
  // - status: every 3 s
  usePollChain(fetchStatus, 3000, Boolean(transport));

  // - selected table tab: every 3 s
  usePollChain(fetchTable, 3000, Boolean(transport && status && !noSession));

  // - equity chart: every 15 s
  usePollChain(fetchEquityChart, 15000, Boolean(transport && status && !noSession));

  // Controls execution
  const executeControlAction = async () => {
    if (!transport || !confirmDialog || !status) return;
    setActionInFlight(true);
    try {
      let args: string[] = [];
      switch (confirmDialog.action) {
        case "pause":
          args = argv.paperPause();
          break;
        case "resume":
          args = argv.paperResume();
          break;
        case "stop":
          args = argv.paperStop(false);
          break;
        case "stop_flatten":
          args = argv.paperStop(true);
          break;
      }

      const res = await transport.run(args);
      // The returned envelope's data replaces the shown status at once
      if (res.ok && res.data) {
        setStatus(res.data as PaperStatus);
      }
    } catch (err: any) {
      setError({ message: err.message || "Failed to execute paper control" });
    } finally {
      setActionInFlight(false);
      setConfirmDialog(null);
    }
  };

  const handleTabChange = (tab: TableTab) => {
    setSelectedTab(tab);
    setTableData(null); // Clear previous table data on switch
    void fetchTable(tab);
  };

  if (loading && !status && !noSession && !error) {
    return (
      <View style={[styles.centerContainer, { backgroundColor: colors.background }]} testID="paper-loading">
        <Loading title="Loading paper session..." />
      </View>
    );
  }

  if (noSession) {
    return (
      <View style={[styles.centerContainer, { backgroundColor: colors.background }]} testID="paper-empty-no-session">
        <EmptyState
          title="No paper session on the PC"
          description="Start one at the PC with: pbt paper start"
        />
      </View>
    );
  }

  if (error && !status) {
    return (
      <View style={[styles.centerContainer, { backgroundColor: colors.background }]} testID="paper-error">
        <ErrorState
          message={error.message}
          problems={error.problems}
          onRetry={() => {
            setLoading(true);
            setError(null);
            void fetchStatus();
          }}
        />
      </View>
    );
  }

  if (!status) {
    return null;
  }

  const stale = isPaperStale(
    status.control_state,
    status.last_bar,
    status.session?.interval
  );

  const sessionId = status.session?.id || "session";
  const alphaName = status.session?.alpha || "unknown";

  // Dialog triggers
  const promptPause = () => {
    setConfirmDialog({
      action: "pause",
      title: "Pause Paper Session",
      message: `Pause paper session ${sessionId} (${alphaName})? The loop on the PC pauses on its next bar.`,
      confirmText: "Pause",
      isDestructive: false,
    });
  };

  const promptResume = () => {
    setConfirmDialog({
      action: "resume",
      title: "Resume Paper Session",
      message: `Resume paper session ${sessionId} (${alphaName})? The loop on the PC resumes.`,
      confirmText: "Resume",
      isDestructive: false,
    });
  };

  const promptStop = () => {
    setConfirmDialog({
      action: "stop",
      title: "Stop Paper Session",
      message: `Stop paper session ${sessionId} (${alphaName})? The loop on the PC stops on its next bar.`,
      confirmText: "Stop",
      isDestructive: true,
    });
  };

  const promptStopFlatten = () => {
    setConfirmDialog({
      action: "stop_flatten",
      title: "Stop and Close Positions",
      message: `Stop paper session ${sessionId} (${alphaName}) and close all its positions at the next bar?`,
      confirmText: "Stop & Flatten",
      isDestructive: true,
    });
  };

  return (
    <View style={[styles.container, { backgroundColor: colors.background }]} testID="paper-screen">
      <ScrollView contentContainerStyle={[styles.content, { padding: spacing.md }]}>
        {/* Header card with session info and state */}
        <Card style={styles.card} testID="paper-session-card">
          <View style={styles.headerRow}>
            <View style={{ flex: 1 }}>
              <Text
                style={[
                  typography.heading,
                  { color: colors.text, fontWeight: "700" },
                ]}
              >
                {status.session?.alpha || "Paper Trading"}
              </Text>
              <Text
                style={[
                  typography.caption,
                  { color: colors.textSecondary, marginTop: 2 },
                ]}
              >
                {status.session?.id} • {status.session?.interval} •{" "}
                {status.session?.feed}
              </Text>
            </View>
            <View style={{ alignItems: "flex-end" }}>
              <Badge
                label={
                  status.control_state === "running"
                    ? "Running"
                    : status.control_state === "paused"
                    ? "Paused"
                    : "Stopped"
                }
                color={
                  status.control_state === "running"
                    ? "green"
                    : status.control_state === "paused"
                    ? "amber"
                    : "neutral"
                }
                testID="badge-control-state"
              />
            </View>
          </View>

          {/* Stale, waiting or stopping status badges */}
          {stale && (
            <View style={{ marginTop: spacing.sm }}>
              <Badge
                label={`No new bar since ${formatTime(status.last_bar)}`}
                subtitle="the PC loop may have stopped"
                color="amber"
                testID="badge-stale"
              />
            </View>
          )}

          {status.last_bar === null && (
            <View style={{ marginTop: spacing.sm }}>
              <Badge
                label="Waiting for the first bar"
                color="amber"
                testID="badge-waiting"
              />
            </View>
          )}

          {status.control_state === "stopped" && status.stop_file && (
            <View style={{ marginTop: spacing.sm }}>
              <Badge
                label={`Stop requested${status.flatten_on_stop ? " (positions will be closed)" : ""}`}
                color="amber"
                testID="badge-stopping"
              />
            </View>
          )}

          {/* Controls Bar */}
          {status.control_state !== "stopped" && (
            <View style={[styles.controlsRow, { marginTop: spacing.md }]}>
              {status.control_state === "running" && (
                <Button
                  title="Pause"
                  variant="secondary"
                  onPress={promptPause}
                  disabled={actionInFlight}
                  style={styles.controlBtn}
                  testID="btn-pause"
                />
              )}
              {status.control_state === "paused" && (
                <Button
                  title="Resume"
                  variant="primary"
                  onPress={promptResume}
                  disabled={actionInFlight}
                  style={styles.controlBtn}
                  testID="btn-resume"
                />
              )}
              <Button
                title="Stop"
                variant="danger"
                onPress={promptStop}
                disabled={actionInFlight}
                style={styles.controlBtn}
                testID="btn-stop"
              />
              <Button
                title="Stop & Flatten"
                variant="outline"
                onPress={promptStopFlatten}
                disabled={actionInFlight}
                style={styles.controlBtn}
                testID="btn-stop-flatten"
              />
            </View>
          )}
        </Card>

        {/* Financial Metrics Summary */}
        <Card style={styles.card} testID="paper-metrics-card">
          <View style={styles.metricsGrid}>
            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Equity
              </Text>
              <Text
                style={[
                  typography.heading,
                  { color: colors.text, fontWeight: "700" },
                ]}
              >
                {formatMoney(status.equity)}
              </Text>
            </View>

            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Cash
              </Text>
              <Text
                style={[
                  typography.heading,
                  { color: colors.text, fontWeight: "700" },
                ]}
              >
                {formatMoney(status.cash)}
              </Text>
            </View>

            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Drawdown
              </Text>
              <Text
                style={[
                  typography.heading,
                  {
                    color:
                      status.drawdown && status.drawdown < 0
                        ? colors.danger
                        : colors.text,
                    fontWeight: "700",
                  },
                ]}
              >
                {formatPercent(status.drawdown, true)}
              </Text>
            </View>

            <View style={styles.metricCell}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Last Bar
              </Text>
              <Text
                style={[
                  typography.body,
                  { color: colors.text, fontWeight: "600" },
                ]}
              >
                {formatTime(status.last_bar)}
              </Text>
            </View>
          </View>

          <View
            style={[
              styles.divider,
              { backgroundColor: colors.border, marginVertical: spacing.sm },
            ]}
          />

          <View style={styles.countsRow}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              Bars:{" "}
              <Text style={{ color: colors.text, fontWeight: "600" }}>
                {formatCount(status.counts.bars)}
              </Text>
            </Text>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              Fills:{" "}
              <Text style={{ color: colors.text, fontWeight: "600" }}>
                {formatCount(status.counts.fills)}
              </Text>
            </Text>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              Decisions:{" "}
              <Text style={{ color: colors.text, fontWeight: "600" }}>
                {formatCount(status.counts.decisions)}
              </Text>
            </Text>
          </View>
        </Card>

        {/* Equity Chart */}
        <Card style={styles.card} testID="paper-chart-card">
          <EquityChart table={equityTable} />
        </Card>

        {/* Positions Section (No open orders) */}
        <Card style={styles.card} testID="paper-positions-card">
          <Text
            style={[
              typography.heading,
              { color: colors.text, fontWeight: "700", marginBottom: spacing.sm },
            ]}
          >
            Positions ({status.positions.length})
          </Text>

          {status.positions.length === 0 ? (
            <Text
              style={[
                typography.body,
                { color: colors.textSecondary, fontStyle: "italic" },
              ]}
              testID="no-positions-text"
            >
              No open positions
            </Text>
          ) : (
            status.positions.map((pos: PaperPosition, idx) => {
              const markPrice =
                pos.qty !== 0 ? pos.market_value / pos.qty : 0;
              const unrealizedPnl =
                pos.market_value - pos.qty * pos.avg_price;

              return (
                <View
                  key={pos.symbol + idx}
                  style={[
                    styles.positionItem,
                    {
                      borderColor: colors.border,
                      paddingVertical: spacing.sm,
                    },
                    idx > 0 && { borderTopWidth: 1 },
                  ]}
                  testID={`position-item-${pos.symbol}`}
                >
                  <View style={styles.positionHeader}>
                    <Text
                      style={[
                        typography.body,
                        { color: colors.text, fontWeight: "700" },
                      ]}
                    >
                      {pos.symbol}
                    </Text>
                    <Text
                      style={[
                        typography.body,
                        {
                          color:
                            unrealizedPnl >= 0 ? colors.success : colors.danger,
                          fontWeight: "700",
                        },
                      ]}
                    >
                      {unrealizedPnl >= 0 ? "+" : ""}
                      {formatMoney(unrealizedPnl)}
                    </Text>
                  </View>

                  <View style={styles.positionDetails}>
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary },
                      ]}
                    >
                      Qty: {pos.qty} • Avg: {formatMoney(pos.avg_price)}
                    </Text>
                    <Text
                      style={[
                        typography.caption,
                        { color: colors.textSecondary },
                      ]}
                    >
                      Mark: {formatMoney(markPrice)} • Val:{" "}
                      {formatMoney(pos.market_value)}
                    </Text>
                  </View>
                </View>
              );
            })
          )}
        </Card>

        {/* Tables Section (Tabs: Fills, Decisions, Events) */}
        <Card style={styles.card} testID="paper-tables-card">
          <View style={styles.tabBar}>
            {(["fills", "decisions", "events"] as TableTab[]).map((tab) => (
              <TouchableOpacity
                key={tab}
                onPress={() => handleTabChange(tab)}
                style={[
                  styles.tabButton,
                  selectedTab === tab && {
                    borderBottomColor: colors.primary,
                    borderBottomWidth: 2,
                  },
                ]}
                testID={`tab-${tab}`}
              >
                <Text
                  style={[
                    typography.body,
                    {
                      color:
                        selectedTab === tab
                          ? colors.primary
                          : colors.textSecondary,
                      fontWeight: selectedTab === tab ? "700" : "500",
                      textTransform: "capitalize",
                    },
                  ]}
                >
                  {tab}
                </Text>
              </TouchableOpacity>
            ))}
          </View>

          <View style={{ marginTop: spacing.md }}>
            <TableContent table={tableData} tab={selectedTab} />
          </View>
        </Card>
      </ScrollView>

      {/* Control Confirm Dialog */}
      {confirmDialog && (
        <ConfirmDialog
          visible={true}
          title={confirmDialog.title}
          message={confirmDialog.message}
          confirmText={confirmDialog.confirmText}
          isDestructive={confirmDialog.isDestructive}
          onConfirm={() => void executeControlAction()}
          onCancel={() => setConfirmDialog(null)}
          testID="paper-confirm-dialog"
        />
      )}
    </View>
  );
}

function TableContent({
  table,
  tab,
}: {
  table: PaperTable | null;
  tab: TableTab;
}) {
  const { colors, typography, spacing } = useTheme();

  if (!table || !table.columns) {
    return (
      <View style={{ paddingVertical: spacing.md }}>
        <Loading title={`Loading ${tab}...`} />
      </View>
    );
  }

  const columns = table.columns as Record<string, any[]>;

  // Count rows
  const rowCount =
    tab === "fills"
      ? columns.fill_id?.length || 0
      : tab === "decisions"
      ? columns.datetime?.length || 0
      : columns.id?.length || 0;

  if (rowCount === 0) {
    return (
      <EmptyState
        title={`No ${tab}`}
        description={`No ${tab} recorded in this session yet.`}
      />
    );
  }

  // Spec: Rows come oldest first from the CLI, the app shows newest first
  const indices: number[] = [];
  for (let i = rowCount - 1; i >= 0; i--) {
    indices.push(i);
  }

  if (tab === "fills") {
    return (
      <View testID="table-fills-content">
        {indices.map((idx) => {
          const fillId = columns.fill_id?.[idx];
          const dt = columns.datetime?.[idx];
          const sym = columns.symbol?.[idx];
          const side = columns.side?.[idx];
          const qty = columns.qty?.[idx];
          const price = columns.price?.[idx];
          const fee = columns.fee?.[idx];
          const pnl = columns.pnl?.[idx];
          const reason = columns.reason?.[idx];

          return (
            <View
              key={`fill-${fillId || idx}`}
              style={[
                styles.tableRow,
                { borderColor: colors.border, paddingVertical: spacing.sm },
                idx !== indices[0] && { borderTopWidth: 1 },
              ]}
              testID={`fill-row-${idx}`}
            >
              <View style={styles.positionHeader}>
                <View style={{ flexDirection: "row", alignItems: "center" }}>
                  <Badge
                    label={side || "TRADE"}
                    color={side === "BUY" ? "green" : "red"}
                  />
                  <Text
                    style={[
                      typography.body,
                      { color: colors.text, fontWeight: "700", marginLeft: 8 },
                    ]}
                  >
                    {sym}
                  </Text>
                </View>
                <Text style={[typography.caption, { color: colors.textSecondary }]}>
                  {formatTime(dt)}
                </Text>
              </View>

              <View style={[styles.positionDetails, { marginTop: 4 }]}>
                <Text style={[typography.caption, { color: colors.textSecondary }]}>
                  Qty: {qty} • Price: {formatMoney(price)}
                </Text>
                <Text style={[typography.caption, { color: colors.textSecondary }]}>
                  Fee: {formatMoney(fee)}
                  {pnl !== null && pnl !== undefined ? ` • PnL: ${formatMoney(pnl)}` : ""}
                </Text>
              </View>

              {reason && (
                <Text
                  style={[
                    typography.caption,
                    { color: colors.textSecondary, marginTop: 2, fontStyle: "italic" },
                  ]}
                >
                  Reason: {reason}
                </Text>
              )}
            </View>
          );
        })}
      </View>
    );
  }

  if (tab === "decisions") {
    return (
      <View testID="table-decisions-content">
        {indices.map((idx) => {
          const dt = columns.datetime?.[idx];
          const sym = columns.symbol?.[idx];
          const rawWeight = columns.raw_weight?.[idx];
          const targetWeight = columns.target_weight?.[idx];
          const rule = columns.rule?.[idx];

          return (
            <View
              key={`decision-${idx}`}
              style={[
                styles.tableRow,
                { borderColor: colors.border, paddingVertical: spacing.sm },
                idx !== indices[0] && { borderTopWidth: 1 },
              ]}
              testID={`decision-row-${idx}`}
            >
              <View style={styles.positionHeader}>
                <Text
                  style={[
                    typography.body,
                    { color: colors.text, fontWeight: "700" },
                  ]}
                >
                  {sym}
                </Text>
                <Text style={[typography.caption, { color: colors.textSecondary }]}>
                  {formatTime(dt)}
                </Text>
              </View>

              <View style={[styles.positionDetails, { marginTop: 4 }]}>
                <Text style={[typography.caption, { color: colors.textSecondary }]}>
                  Target: {formatPercent(targetWeight)} (Raw: {formatPercent(rawWeight)})
                </Text>
                <Badge label={rule || "RULE"} color="neutral" />
              </View>
            </View>
          );
        })}
      </View>
    );
  }

  // Events tab
  return (
    <View testID="table-events-content">
      {indices.map((idx) => {
        const id = columns.id?.[idx];
        const at = columns.at?.[idx];
        const code = columns.code?.[idx];
        const detailsRaw = columns.details?.[idx];

        let formattedDetails = "";
        if (typeof detailsRaw === "string") {
          try {
            const parsed = JSON.parse(detailsRaw);
            formattedDetails = JSON.stringify(parsed, null, 2);
          } catch {
            formattedDetails = detailsRaw;
          }
        } else if (detailsRaw && typeof detailsRaw === "object") {
          formattedDetails = JSON.stringify(detailsRaw, null, 2);
        }

        return (
          <View
            key={`event-${id || idx}`}
            style={[
              styles.tableRow,
              { borderColor: colors.border, paddingVertical: spacing.sm },
              idx !== indices[0] && { borderTopWidth: 1 },
            ]}
            testID={`event-row-${idx}`}
          >
            <View style={styles.positionHeader}>
              <Badge label={code || "EVENT"} color="amber" />
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                {formatTime(at)}
              </Text>
            </View>

            {formattedDetails ? (
              <Text
                style={[
                  typography.caption,
                  {
                    color: colors.textSecondary,
                    marginTop: 4,
                    fontFamily: "monospace",
                  },
                ]}
              >
                {formattedDetails}
              </Text>
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  centerContainer: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    padding: 16,
  },
  content: {
    flexGrow: 1,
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
  controlsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  controlBtn: {
    flex: 1,
    minWidth: 110,
  },
  metricsGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
  },
  metricCell: {
    width: "48%",
    marginBottom: 12,
  },
  countsRow: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
  divider: {
    height: 1,
  },
  positionItem: {
    marginVertical: 4,
  },
  positionHeader: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  positionDetails: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
  tabBar: {
    flexDirection: "row",
    borderBottomWidth: 1,
    borderBottomColor: "#333",
  },
  tabButton: {
    flex: 1,
    paddingVertical: 10,
    alignItems: "center",
  },
  tableRow: {
    marginVertical: 4,
  },
});
