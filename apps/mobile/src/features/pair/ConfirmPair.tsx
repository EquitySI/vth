import React, { useState } from "react";
import { View, Text, StyleSheet, TouchableOpacity } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { MonoText } from "../../components/MonoText";
import { getEncryptionBadge } from "../../connection/address";
import { formatFingerprint, normalizeFingerprint } from "../../api/tls";
import type { Target } from "../../api/pairing";

export interface ConfirmPairProps {
  target: Target;
  code: string;
  deviceName: string;
  serverName?: string | null;
  existingServerName?: string | null;
  onConfirm: () => void;
  onBack: () => void;
  isLoading: boolean;
  error: string | null;
}

export function ConfirmPair({
  target,
  code: _code,
  deviceName,
  serverName,
  existingServerName,
  onConfirm,
  onBack,
  isLoading,
  error,
}: ConfirmPairProps) {
  const { colors, typography, spacing } = useTheme();
  const badgeInfo = getEncryptionBadge(target.host, target.scheme, target.fp);
  const fingerprint =
    target.scheme === "https" && target.fp
      ? normalizeFingerprint(target.fp)
      : null;
  const [fingerprintConfirmed, setFingerprintConfirmed] = useState(false);
  const needsFingerprintConfirmation = target.scheme === "https";
  const canConfirm =
    !needsFingerprintConfirmation || (fingerprint !== null && fingerprintConfirmed);

  return (
    <Card style={styles.card}>
      <Text
        style={[
          styles.title,
          typography.heading,
          { color: colors.text, marginBottom: spacing.md },
        ]}
      >
        Confirm Pairing
      </Text>

      {existingServerName ? (
        <View
          style={[
            styles.warningBox,
            { backgroundColor: colors.warningBg, marginBottom: spacing.md },
          ]}
        >
          <Text
            style={[
              typography.body,
              { color: colors.warning, fontWeight: "600" },
            ]}
          >
            This replaces the pairing with {existingServerName}
          </Text>
        </View>
      ) : null}

      <View style={styles.row}>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          Server Name:
        </Text>
        <Text
          style={[
            typography.body,
            { color: colors.text, fontWeight: "600", marginTop: 2 },
          ]}
          testID="confirm-server-name"
        >
          {serverName || target.host}
        </Text>
      </View>

      <View style={[styles.row, { marginTop: spacing.sm }]}>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          Server Address:
        </Text>
        <Text
          style={[
            typography.body,
            { color: colors.text, fontWeight: "600", marginTop: 2 },
          ]}
          testID="confirm-address"
        >
          {`${target.host}:${target.port}`}
        </Text>
      </View>

      <View style={[styles.row, { marginTop: spacing.sm }]}>
        <Text style={[typography.caption, { color: colors.textSecondary }]}>
          Device Name:
        </Text>
        <Text
          style={[
            typography.body,
            { color: colors.text, fontWeight: "600", marginTop: 2 },
          ]}
          testID="confirm-device-name"
        >
          {deviceName}
        </Text>
      </View>

      <View style={[styles.row, { marginTop: spacing.sm }]}>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, marginBottom: 4 },
          ]}
        >
          Network Security:
        </Text>
        <Badge
          label={badgeInfo.badge}
          subtitle={badgeInfo.subtitle}
          color={badgeInfo.color}
        />
      </View>

      {needsFingerprintConfirmation ? (
        <View
          style={[
            styles.fingerprintBox,
            { backgroundColor: colors.surfaceSubtle, marginTop: spacing.md },
          ]}
        >
          <Text style={[typography.caption, { color: colors.textSecondary }]}>
            Certificate fingerprint (SHA-256)
          </Text>
          {fingerprint ? (
            <MonoText testID="tls-fingerprint">
              {formatFingerprint(fingerprint)}
            </MonoText>
          ) : (
            <Text style={[typography.caption, { color: colors.danger }]}>
              This encrypted link has no valid certificate fingerprint.
            </Text>
          )}
          <TouchableOpacity
            onPress={() => setFingerprintConfirmed((value) => !value)}
            disabled={fingerprint === null}
            style={[
              styles.checkboxRow,
              { marginTop: spacing.sm, minHeight: 44 },
            ]}
            activeOpacity={0.7}
            accessibilityRole="checkbox"
            accessibilityState={{
              checked: fingerprintConfirmed,
              disabled: fingerprint === null,
            }}
            accessibilityLabel="I compared this fingerprint with the one shown on the PC"
            testID="tls-fingerprint-confirm"
          >
            <View
              style={[
                styles.checkboxBox,
                {
                  borderColor: colors.primary,
                  backgroundColor: fingerprintConfirmed
                    ? colors.primary
                    : "transparent",
                },
              ]}
            >
              {fingerprintConfirmed ? (
                <Text
                  style={{ color: colors.primaryText, fontSize: 12, fontWeight: "bold" }}
                >
                  ✓
                </Text>
              ) : null}
            </View>
            <Text
              style={[
                typography.caption,
                { color: colors.text, flex: 1 },
              ]}
            >
              I compared this fingerprint with the one shown on the PC.
            </Text>
          </TouchableOpacity>
        </View>
      ) : null}

      {error ? (
        <Text
          style={[
            styles.errorText,
            typography.caption,
            { color: colors.danger, marginTop: spacing.md },
          ]}
          testID="confirm-error"
        >
          {error}
        </Text>
      ) : null}

      <View style={[styles.actions, { marginTop: spacing.lg }]}>
        <Button
          title="Back"
          onPress={onBack}
          variant="secondary"
          disabled={isLoading}
          style={{ flex: 1, marginRight: spacing.sm }}
          testID="btn-confirm-back"
        />
        <Button
          title="Confirm & Pair"
          onPress={onConfirm}
          variant="primary"
          loading={isLoading}
          disabled={!canConfirm}
          testID="btn-confirm-pair"
          style={{ flex: 1, marginLeft: spacing.sm }}
          testID="btn-confirm-pair"
        />
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 20,
    width: "100%",
  },
  title: {
    textAlign: "left",
  },
  warningBox: {
    padding: 12,
    borderRadius: 8,
  },
  row: {
    marginBottom: 8,
  },
  fingerprintBox: {
    padding: 12,
    borderRadius: 8,
  },
  checkboxRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  checkboxBox: {
    width: 20,
    height: 20,
    borderRadius: 4,
    borderWidth: 2,
    marginRight: 8,
    alignItems: "center",
    justifyContent: "center",
  },
  errorText: {
    textAlign: "center",
  },
  actions: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
});
