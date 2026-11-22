import React from "react";
import { View, Text, StyleSheet } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { getEncryptionBadge } from "../../connection/address";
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
  errorText: {
    textAlign: "center",
  },
  actions: {
    flexDirection: "row",
    justifyContent: "space-between",
  },
});
