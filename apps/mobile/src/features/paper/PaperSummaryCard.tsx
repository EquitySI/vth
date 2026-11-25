import React, { useState, useCallback, useEffect, useRef } from "react";
import { View, Text, StyleSheet, TouchableOpacity } from "react-native";
import { useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Loading } from "../../components/Loading";
import { ErrorState } from "../../components/ErrorState";
import { useConnection } from "../../connection/provider";
import { argv } from "../../api/argv";
import type { PaperStatus } from "../../api/types";
import { formatMoney, formatPercent, formatTime } from "../runs/format";
import { isPaperStale } from "./stale";
import { usePollChain } from "./polling";

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

export function PaperSummaryCard() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const router = useRouter();
  const connection = useSafeConnection();
  const transport = connection?.transport || null;

  const [status, setStatus] = useState<PaperStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [noSession, setNoSession] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tRef = useRef(t);

  useEffect(() => {
    tRef.current = t;
  }, [t]);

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
      } else {
        setError(res.error?.message || tRef.current.paper.failedToFetchStatus);
      }
    } catch (err: any) {
      if (err.code === "PAPER_ERROR") {
        setNoSession(true);
        setStatus(null);
        setError(null);
      } else {
        setError(err.message || tRef.current.paper.networkError);
      }
    } finally {
      setLoading(false);
    }
  }, [transport]);

  // Spec 30 Section 6.10.2: Paper summary on focus, then every 15 s
  usePollChain(fetchStatus, 15000, Boolean(transport));

  const handlePress = () => {
    router.push("/paper");
  };

  if (loading && !status && !noSession && !error) {
    return (
      <Card style={styles.card} testID="card-paper-summary">
        <Loading title={t.paper.loadingStatus} testID="paper-summary-loading" />
      </Card>
    );
  }

  if (noSession) {
    return (
      <Card style={styles.card}>
        <TouchableOpacity
          onPress={handlePress}
          activeOpacity={0.7}
          accessibilityRole="button"
          accessibilityLabel={`${t.paper.title}: ${t.paper.noSessionTitle}`}
          testID="card-paper-summary"
        >
          <Text
            style={[
              typography.heading,
              { color: colors.text, fontWeight: "700" },
            ]}
          >
            {t.paper.title}
          </Text>
          <Text
            style={[
              typography.body,
              { color: colors.textSecondary, marginTop: spacing.xs },
            ]}
          >
            {t.paper.noSessionTitle}
          </Text>
          <Text
            style={[
              typography.caption,
              { color: colors.textSecondary, marginTop: spacing.xs },
            ]}
          >
            {t.paper.noSessionDescription}
          </Text>
        </TouchableOpacity>
      </Card>
    );
  }

  if (error && !status) {
    return (
      <Card style={styles.card} testID="card-paper-summary">
        <ErrorState message={error} onRetry={() => void fetchStatus()} testID="paper-summary-error" />
      </Card>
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

  const getStateBadge = () => {
    if (status.control_state === "running") {
      if (stale) {
        return (
          <Badge
            label={t.paper.stateStale}
            subtitle={t.paper.pcLoopMayHaveStopped}
            color="amber"
          />
        );
      }
      if (status.last_bar === null) {
        return <Badge label={t.paper.stateWaitingFirstBar} color="amber" />;
      }
      return <Badge label={t.paper.stateRunning} color="green" />;
    }
    if (status.control_state === "paused") {
      return <Badge label={t.paper.statePaused} color="amber" />;
    }
    if (status.control_state === "stopped") {
      if (status.stop_file) {
        return <Badge label={t.paper.stateStopRequested} color="amber" />;
      }
      return <Badge label={t.paper.stateStopped} color="neutral" />;
    }
    return <Badge label={status.control_state} color="neutral" />;
  };

  return (
    <Card style={styles.card}>
      <TouchableOpacity
        onPress={handlePress}
        activeOpacity={0.7}
        accessibilityRole="button"
        accessibilityLabel={`Paper trading summary for ${status.session?.alpha || "session"}`}
        testID="card-paper-summary"
      >
        <View style={styles.headerRow}>
          <View style={{ flex: 1 }}>
            <Text
              style={[
                typography.heading,
                { color: colors.text, fontWeight: "700" },
              ]}
            >
              {t.paper.title}
            </Text>
            <Text
              style={[
                typography.caption,
                { color: colors.textSecondary, marginTop: 2 },
              ]}
            >
              {status.session?.alpha || t.paper.paperSessionFallback}
            </Text>
          </View>
          {getStateBadge()}
        </View>

        {stale && (
          <View style={{ marginTop: spacing.sm }}>
            <Badge
              label={t.paper.noNewBarSince(formatTime(status.last_bar))}
              subtitle={t.paper.pcLoopMayHaveStopped}
              color="amber"
            />
          </View>
        )}

        <View
          style={[
            styles.divider,
            { backgroundColor: colors.border, marginVertical: spacing.sm },
          ]}
        />

        <View style={styles.detailsRow}>
          <View style={styles.detailCol}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {t.paper.equity}
            </Text>
            <Text
              style={[
                typography.body,
                { color: colors.text, fontWeight: "600" },
              ]}
            >
              {formatMoney(status.equity)}
            </Text>
          </View>

          <View style={styles.detailCol}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {t.paper.drawdown}
            </Text>
            <Text
              style={[
                typography.body,
                {
                  color:
                    status.drawdown && status.drawdown < 0
                      ? colors.danger
                      : colors.text,
                  fontWeight: "600",
                },
              ]}
            >
              {formatPercent(status.drawdown, true)}
            </Text>
          </View>

          <View style={styles.detailCol}>
            <Text style={[typography.caption, { color: colors.textSecondary }]}>
              {t.paper.lastBar}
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
      </TouchableOpacity>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 16,
    marginBottom: 12,
  },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  divider: {
    height: 1,
  },
  detailsRow: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
  detailCol: {
    flex: 1,
  },
});
