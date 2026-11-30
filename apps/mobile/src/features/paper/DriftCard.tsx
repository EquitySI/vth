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

/** A number the report gave; `null`, a missing key (an older server) or NaN is not one. */
const known = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);

export function formatBpsUnit(value: number, signed = true): string {
  return `${signed && value >= 0 ? "+" : ""}${value.toFixed(2)} bps`;
}

/** `fill_rate` is 0..1; a real 0 shows as 0.0%. */
export function formatRate(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

/** An ISO time in the phone's local time; text that is not a time is shown as received. */
export function formatLocalTime(iso: string): string {
  const at = Date.parse(iso);
  return Number.isNaN(at) ? iso : new Date(at).toLocaleString();
}

type FillKey = "implementation_shortfall_bps" | "fill_rate" | "fee_delta" | "tracking_error_bps";
const METRICS: readonly [FillKey, "shortfall" | "fillRate" | "feeDelta" | "tracking", (v: number) => string][] = [
  ["implementation_shortfall_bps", "shortfall", (v) => formatBpsUnit(v)],
  ["fill_rate", "fillRate", formatRate],
  ["fee_delta", "feeDelta", (v) => formatBpsUnit(v)],
  ["tracking_error_bps", "tracking", (v) => formatBpsUnit(v, false)],
];

export interface DriftCardProps {
  transport: Transport | null;
}

/**
 * Read-only drift of one connector account (`vth live drift`): the decision close against the
 * venue quote at submit, and the fill metrics from the fills already stored. A `null` metric is
 * unknown with the report's reason, never zero. The `next` command is selectable text only.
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
  const fills = drift?.fills;
  const fillState = fills?.state === "read" || fills?.state === "stale" ? fills.state : "unknown";
  const unknown = (reason: string | null | undefined): string =>
    !reason ? t.drift.stateUnknown : reason.startsWith("unknown") ? reason : t.drift.unknownWhy(reason);
  const symbolValue = (v: number | null | undefined, show: (v: number) => string): string =>
    known(v) ? show(v) : t.drift.stateUnknown;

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
          <View style={{ flexDirection: "row", alignItems: "center", marginTop: spacing.sm }}>
            <Text style={[label, { marginRight: spacing.sm }]}>{t.drift.fillState}</Text>
            <Badge
              label={fillState === "read" ? t.drift.fillStateRead : fillState === "stale" ? t.drift.fillStateStale : t.drift.fillStateUnknown}
              color={fillState === "read" ? "green" : fillState === "stale" ? "amber" : "neutral"}
              testID="drift-fill-state"
            />
          </View>
          {fills?.reason ? <Text style={label} testID="drift-fill-reason">{fills.reason}</Text> : null}
          {fills && "read_through" in fills && (
            <View style={{ marginTop: spacing.xs }}>
              <Text style={label}>{t.drift.readThrough}</Text>
              <Text style={value} testID="drift-read-through">
                {fills.read_through ? formatLocalTime(fills.read_through) : t.drift.stateUnknown}
              </Text>
            </View>
          )}
          {fillState !== "read" && fills?.next ? (
            <View style={{ marginTop: spacing.xs }}>
              <Text style={label}>{t.drift.next}</Text>
              <Text selectable style={value} testID="drift-next">{fills.next}</Text>
            </View>
          ) : null}
          {METRICS.map(([key, name, show]) => {
            const v = fills?.[key];
            return (
              <View key={key} style={{ marginTop: spacing.xs }}>
                <Text style={label}>{t.drift[name]}</Text>
                <Text style={value} testID={`drift-${key}`}>
                  {known(v) ? show(v) : unknown(fills?.reasons?.[key] ?? fills?.reason)}
                </Text>
              </View>
            );
          })}
          {drift.symbols.length === 0 && <Text style={[label, { marginTop: spacing.sm }]}>{t.drift.noOrders}</Text>}
          {drift.symbols.map((row) => (
            <View key={row.symbol} style={{ marginTop: spacing.xs }}>
              <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
                <Text style={value}>{row.symbol}</Text>
                <Text style={{ color: row.alert ? colors.danger : colors.text, ...typography.body }}>
                  {formatBps(row.weighted_bps)}
                </Text>
              </View>
              <Text style={label} testID={`drift-symbol-shortfall-${row.symbol}`}>
                {`${t.drift.shortfall}: ${symbolValue(row.shortfall_bps, (v) => formatBpsUnit(v))}`}
              </Text>
              <Text style={label} testID={`drift-symbol-fill-rate-${row.symbol}`}>
                {`${t.drift.fillRate}: ${symbolValue(row.fill_rate, formatRate)}`}
              </Text>
            </View>
          ))}
        </View>
      )}
    </Card>
  );
}
