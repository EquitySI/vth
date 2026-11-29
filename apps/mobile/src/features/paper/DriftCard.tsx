import React, { useEffect, useRef, useState } from "react";
import { View, Text, TouchableOpacity } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Banner } from "../../components/Banner";
import { argv } from "../../api/argv";
import { unwrap } from "../../api/errors";
import type { Envelope, Transport } from "../../api/transport";
import type { LiveDrift } from "../../api/types";
import { listAccounts } from "../connectors/api";

/** `null` is "unknown", never zero. */
export function formatBps(value: number | null | undefined): string {
  if (value === null || value === undefined) return "–";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}

const formatMs = (value: number | null): string => (value === null ? "–" : `${value} ms`);

export interface DriftCardProps {
  transport: Transport | null;
}

/**
 * Read-only drift of one connector account (`vth live drift`): the decision close against the
 * venue quote at submit. Venue fills are not stored, so the fill metrics always read as unknown.
 */
export function DriftCard({ transport }: DriftCardProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const tRef = useRef(t);
  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const [accounts, setAccounts] = useState<string[] | null>(null);
  const [account, setAccount] = useState<string | null>(null);
  const [drift, setDrift] = useState<LiveDrift | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!transport) return;
    let alive = true;
    listAccounts(transport)
      .then((rows) => {
        if (!alive) return;
        const keys = (Array.isArray(rows) ? rows : []).map((row) => row.key);
        setAccounts(keys);
        setAccount((current) => current ?? keys[0] ?? null);
      })
      .catch((err: any) => {
        if (alive) setError(err?.message || tRef.current.drift.failed);
      });
    return () => {
      alive = false;
    };
  }, [transport]);

  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (!transport || !account) return;
    let alive = true;
    transport
      .run(argv.liveDrift(account))
      .then((envelope) => {
        if (!alive) return;
        setDrift(unwrap<LiveDrift>(envelope as Envelope<LiveDrift>));
        setError(null);
      })
      .catch((err: any) => {
        if (!alive) return;
        const forbidden = err?.code === "FORBIDDEN_COMMAND" || err?.kind === "FORBIDDEN_COMMAND";
        setError(
          forbidden
            ? tRef.current.drift.notAvailableFromPhone
            : err?.message || tRef.current.drift.failed
        );
      });
    return () => {
      alive = false;
    };
  }, [transport, account, reload]);

  const label = { color: colors.textSecondary, ...typography.caption };
  const value = { color: colors.text, ...typography.body };
  const stateText = (state: "ok" | "alert" | "unknown") =>
    state === "alert" ? t.drift.stateAlert : state === "ok" ? t.drift.stateOk : t.drift.stateUnknown;
  const slip = drift?.summary.arrival_slippage_bps;

  return (
    <Card testID="drift-card" accessibilityLabel={t.drift.title}>
      <Text style={{ color: colors.text, ...typography.heading }}>{t.drift.title}</Text>
      <Text style={[label, { marginBottom: spacing.sm }]}>{t.drift.subtitle}</Text>
      {accounts !== null && accounts.length === 0 && <Text style={label}>{t.drift.noAccount}</Text>}
      {accounts !== null && accounts.length > 1 && (
        <View style={{ flexDirection: "row", flexWrap: "wrap", marginBottom: spacing.sm }}>
          {accounts.map((key) => (
            <TouchableOpacity
              key={key}
              accessibilityRole="button"
              accessibilityLabel={`${t.drift.account} ${key}`}
              onPress={() => setAccount(key)}
              style={{ marginRight: spacing.sm }}
            >
              <Text style={{ color: key === account ? colors.primary : colors.textSecondary }}>{key}</Text>
            </TouchableOpacity>
          ))}
        </View>
      )}
      {error && <Banner type="error" message={error} onAction={() => setReload((n) => n + 1)} testID="drift-error" />}
      {drift && (
        <View>
          {drift.alert.state === "alert" && (
            <Banner
              type="warning"
              message={t.drift.alertBanner(drift.alert.symbols.join(", "), drift.threshold_bps)}
              testID="drift-alert"
            />
          )}
          <View style={{ flexDirection: "row", alignItems: "center", marginVertical: spacing.sm }}>
            <Badge
              label={stateText(drift.alert.state)}
              color={drift.alert.state === "alert" ? "red" : drift.alert.state === "ok" ? "green" : "neutral"}
              testID="drift-state"
            />
            <Text style={[label, { marginLeft: spacing.sm }]}>{drift.account}</Text>
          </View>
          <Text style={label}>{t.drift.weighted}</Text>
          <Text style={value} testID="drift-weighted">{formatBps(slip?.weighted_bps)}</Text>
          <Text style={label}>{t.drift.worst}</Text>
          <Text style={value}>{formatBps(slip?.worst_bps)}</Text>
          <Text style={label}>{t.drift.latency}</Text>
          <Text style={value}>
            {formatMs(drift.summary.latency.median_ms)} / {formatMs(drift.summary.latency.p95_ms)}
          </Text>
          <Text style={label}>{t.drift.orders}</Text>
          <Text style={value}>
            {t.drift.ordersValue(slip?.measured ?? 0, drift.summary.sent, drift.outcomes.submits)}
          </Text>
          {([t.drift.shortfall, t.drift.fillRate, t.drift.feeDelta, t.drift.tracking] as const).map((name) => (
            <View key={name} style={{ marginTop: spacing.xs }}>
              <Text style={label}>{name}</Text>
              <Text style={value}>{t.drift.unknownFills}</Text>
            </View>
          ))}
          {drift.symbols.length === 0 && <Text style={[label, { marginTop: spacing.sm }]}>{t.drift.noOrders}</Text>}
          {drift.symbols.map((row) => (
            <View key={row.symbol} style={{ flexDirection: "row", justifyContent: "space-between", marginTop: spacing.xs }}>
              <Text style={value}>{row.symbol}</Text>
              <Text style={{ color: row.alert ? colors.danger : colors.text, ...typography.body }}>
                {formatBps(row.weighted_bps)}
              </Text>
            </View>
          ))}
        </View>
      )}
    </Card>
  );
}
