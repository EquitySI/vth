import React, { useState } from "react";
import { View, Text, TextInput, StyleSheet, TouchableOpacity } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { MonoText } from "../../components/MonoText";
import { getEncryptionBadge } from "../../connection/address";
import { formatFingerprint, normalizeFingerprint } from "../../api/tls";
import type { Target } from "../../api/pairing";
import { formatHostPort } from "./link";
import { validDeviceName } from "./state";
import { usePairStrings } from "./strings";

export interface ConfirmPairProps {
  target: Target;
  code: string;
  deviceName: string;
  onDeviceNameChange: (text: string) => void;
  serverName?: string | null;
  existingServerName?: string | null;
  publicAck: boolean;
  onPublicAck: (checked: boolean) => void;
  onConfirm: () => void;
  onBack: () => void;
  isLoading: boolean;
  error: string | null;
  /** Seconds left of the PC's pairing lock; Pair waits for 0. */
  lockSeconds?: number;
}

interface CheckboxProps {
  checked: boolean;
  disabled?: boolean;
  label: string;
  color: string;
  onPress: () => void;
  testID: string;
}

function Checkbox({ checked, disabled = false, label, color, onPress, testID }: CheckboxProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  return (
    <TouchableOpacity
      onPress={onPress}
      disabled={disabled}
      style={[styles.checkboxRow, { marginTop: spacing.sm, minHeight: minTouchTarget }]}
      activeOpacity={0.7}
      accessibilityRole="checkbox"
      accessibilityState={{ checked, disabled }}
      accessibilityLabel={label}
      testID={testID}
    >
      <View
        style={[
          styles.checkboxBox,
          { borderColor: color, backgroundColor: checked ? color : "transparent" },
        ]}
      >
        {checked ? (
          <Text style={{ color: colors.primaryText, fontSize: 12, fontWeight: "bold" }}>✓</Text>
        ) : null}
      </View>
      <Text style={[typography.caption, { color: colors.text, flex: 1 }]}>{label}</Text>
    </TouchableOpacity>
  );
}

/** The second step: check the address before anything is sent. */
export function ConfirmPair({
  target,
  code,
  deviceName,
  onDeviceNameChange,
  serverName,
  existingServerName,
  publicAck,
  onPublicAck,
  onConfirm,
  onBack,
  isLoading,
  error,
  lockSeconds = 0,
}: ConfirmPairProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();
  const s = usePairStrings();
  const badgeInfo = getEncryptionBadge(target.host, target.scheme, target.fp);
  const fingerprint =
    target.scheme === "https" && target.fp ? normalizeFingerprint(target.fp) : null;
  const [fingerprintConfirmed, setFingerprintConfirmed] = useState(false);
  const needsFingerprintConfirmation = target.scheme === "https";
  const nameOk = validDeviceName(deviceName);
  const canConfirm =
    nameOk &&
    lockSeconds === 0 &&
    (!needsFingerprintConfirmation || (fingerprint !== null && fingerprintConfirmed)) &&
    (!badgeInfo.requiresConfirm || publicAck);

  const caption = [typography.caption, { color: colors.textSecondary }];
  const value = [typography.body, styles.value, { color: colors.text }];

  return (
    <Card style={styles.card}>
      <Text style={[typography.heading, { color: colors.text, marginBottom: spacing.md }]}>
        {s.checkTitle}
      </Text>

      {existingServerName ? (
        <View
          style={[styles.box, { backgroundColor: colors.warningBg, marginBottom: spacing.md }]}
        >
          <Text style={[typography.body, { color: colors.warning, fontWeight: "600" }]}>
            {t.pair.replacesPairingWith(existingServerName)}
          </Text>
        </View>
      ) : null}

      <View style={styles.row}>
        <Text style={caption}>{s.server}</Text>
        <Text style={value} testID="confirm-server-name">
          {serverName || target.host}
        </Text>
      </View>
      <View style={styles.row}>
        <Text style={caption}>{s.address}</Text>
        <Text style={value} testID="confirm-address">
          {formatHostPort(target.host, target.port)}
        </Text>
      </View>
      <View style={styles.row}>
        <Text style={[...caption, { marginBottom: 4 }]}>{s.network}</Text>
        <Badge label={badgeInfo.badge} subtitle={badgeInfo.subtitle} color={badgeInfo.color} />
      </View>
      <View style={styles.row}>
        <Text style={caption}>{s.codeLabel}</Text>
        <MonoText testID="confirm-code">{code}</MonoText>
      </View>

      {badgeInfo.requiresConfirm ? (
        <Checkbox
          checked={publicAck}
          disabled={isLoading}
          label={t.pair.understandUnencrypted}
          color={colors.danger}
          onPress={() => onPublicAck(!publicAck)}
          testID="public-ack"
        />
      ) : null}

      {needsFingerprintConfirmation ? (
        <View
          style={[styles.box, { backgroundColor: colors.surfaceSubtle, marginTop: spacing.md }]}
        >
          <Text style={caption}>{t.pair.certFingerprint}</Text>
          {fingerprint ? (
            <MonoText testID="tls-fingerprint">{formatFingerprint(fingerprint)}</MonoText>
          ) : (
            <Text style={[typography.caption, { color: colors.danger }]}>
              {t.pair.invalidFingerprint}
            </Text>
          )}
          <Checkbox
            checked={fingerprintConfirmed}
            disabled={fingerprint === null || isLoading}
            label={t.pair.compareFingerprint}
            color={colors.primary}
            onPress={() => setFingerprintConfirmed((previous) => !previous)}
            testID="tls-fingerprint-confirm"
          />
        </View>
      ) : null}

      <View style={{ marginTop: spacing.md }}>
        <Text style={[...caption, { marginBottom: 4 }]}>{s.nameLabel}</Text>
        <TextInput
          style={[
            styles.input,
            typography.body,
            {
              backgroundColor: colors.surfaceSubtle,
              color: colors.text,
              borderColor: nameOk ? colors.border : colors.danger,
              minHeight: minTouchTarget,
            },
          ]}
          value={deviceName}
          onChangeText={onDeviceNameChange}
          editable={!isLoading}
          accessibilityLabel={s.nameLabel}
          testID="confirm-device-name"
        />
        {nameOk ? null : (
          <Text style={[typography.caption, { color: colors.danger }]}>{s.nameProblem}</Text>
        )}
      </View>

      {error ? (
        <Text
          style={[styles.message, typography.caption, { color: colors.danger }]}
          accessibilityRole="alert"
          testID="confirm-error"
        >
          {error}
        </Text>
      ) : null}
      {lockSeconds > 0 ? (
        <Text
          style={[styles.message, typography.caption, { color: colors.warning }]}
          testID="confirm-locked"
        >
          {t.pair.tooManyWrongCodes(lockSeconds)}
        </Text>
      ) : null}

      <Button
        title={s.pair}
        onPress={onConfirm}
        loading={isLoading}
        disabled={!canConfirm}
        testID="btn-confirm-pair"
        style={{ marginTop: spacing.lg }}
      />
      <Text style={[...caption, styles.message]}>{s.notSent}</Text>
      <Button
        title={s.change}
        onPress={onBack}
        variant="secondary"
        disabled={isLoading}
        testID="btn-confirm-back"
        style={{ marginTop: spacing.sm }}
      />
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 20,
    width: "100%",
  },
  box: {
    padding: 12,
    borderRadius: 8,
  },
  row: {
    marginBottom: 12,
  },
  value: {
    fontWeight: "600",
    marginTop: 2,
  },
  input: {
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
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
  message: {
    textAlign: "center",
    marginTop: 8,
  },
});
