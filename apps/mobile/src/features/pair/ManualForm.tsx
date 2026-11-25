import React, { useState, useEffect } from "react";
import {
  View,
  Text,
  TextInput,
  StyleSheet,
  TouchableOpacity,
} from "react-native";
import * as Device from "expo-device";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { getEncryptionBadge } from "../../connection/address";
import type { Target } from "../../api/pairing";

export interface ManualFormProps {
  onProceed: (target: Target, code: string, deviceName: string) => void;
  isLoading: boolean;
  error: string | null;
  rateLimitRetryAfterS?: number;
  onScanPress?: () => void;
}

export function ManualForm({
  onProceed,
  isLoading,
  error,
  rateLimitRetryAfterS = 0,
  onScanPress,
}: ManualFormProps) {
  const { colors, typography, spacing, minTouchTarget } = useTheme();
  const { t } = useI18n();

  const [host, setHost] = useState("");
  const [port, setPort] = useState("8765");
  const [code, setCode] = useState("");
  const [deviceName, setDeviceName] = useState(
    Device.deviceName || Device.modelName || "Mobile Remote"
  );
  const [acknowledgedUnencrypted, setAcknowledgedUnencrypted] = useState(false);
  const [countdown, setCountdown] = useState(rateLimitRetryAfterS);
  const [prevRetryAfterS, setPrevRetryAfterS] = useState(rateLimitRetryAfterS);

  if (rateLimitRetryAfterS !== prevRetryAfterS) {
    setPrevRetryAfterS(rateLimitRetryAfterS);
    setCountdown(rateLimitRetryAfterS);
  }

  useEffect(() => {
    if (countdown <= 0) return;
    const timer = setInterval(() => {
      setCountdown((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [countdown]);

  const badgeInfo = host.trim()
    ? getEncryptionBadge(host.trim(), "http")
    : null;

  const isPublicAndUnacknowledged =
    badgeInfo?.requiresConfirm && !acknowledgedUnencrypted;

  const isFormValid =
    host.trim().length > 0 &&
    port.trim().length > 0 &&
    !isNaN(Number(port)) &&
    Number(port) >= 1 &&
    Number(port) <= 65535 &&
    code.trim().length > 0 &&
    deviceName.trim().length > 0 &&
    !isPublicAndUnacknowledged &&
    countdown === 0;

  const handleSubmit = () => {
    if (!isFormValid) return;
    const target: Target = {
      scheme: "http",
      host: host.trim(),
      port: Number(port.trim()),
    };
    onProceed(target, code.trim(), deviceName.trim());
  };

  return (
    <Card style={styles.card}>
      <Text
        style={[
          styles.title,
          typography.heading,
          { color: colors.text, marginBottom: spacing.md },
        ]}
      >
        {t.pair.manualPairing}
      </Text>

      {onScanPress ? (
        <View style={{ marginBottom: spacing.md }}>
          <Button
            title={t.pair.scanQrCode}
            onPress={onScanPress}
            variant="secondary"
            testID="btn-switch-scan"
          />
        </View>
      ) : null}

      {/* Host */}
      <View style={styles.inputGroup}>
        <Text
          style={[
            styles.label,
            typography.caption,
            { color: colors.textSecondary },
          ]}
        >
          {t.pair.hostLabel}
        </Text>
        <TextInput
          style={[
            styles.input,
            typography.body,
            {
              backgroundColor: colors.surfaceSubtle,
              color: colors.text,
              borderColor: colors.border,
            },
          ]}
          placeholder={t.pair.hostPlaceholder}
          placeholderTextColor={colors.textSecondary}
          value={host}
          onChangeText={setHost}
          autoCapitalize="none"
          autoCorrect={false}
          accessibilityLabel="Host"
          testID="input-host"
        />
      </View>

      {/* Live Badge */}
      {badgeInfo ? (
        <View style={{ marginBottom: spacing.md }}>
          <Badge
            label={badgeInfo.badge}
            subtitle={badgeInfo.subtitle}
            color={badgeInfo.color}
          />
        </View>
      ) : null}

      {/* Public IP Acknowledgment Checkbox */}
      {badgeInfo?.requiresConfirm ? (
        <TouchableOpacity
          onPress={() => setAcknowledgedUnencrypted(!acknowledgedUnencrypted)}
          style={[
            styles.checkboxRow,
            {
              backgroundColor: colors.dangerBg,
              padding: spacing.sm,
              borderRadius: 8,
              marginBottom: spacing.md,
              minHeight: minTouchTarget,
            },
          ]}
          activeOpacity={0.7}
          accessibilityRole="checkbox"
          accessibilityState={{ checked: acknowledgedUnencrypted }}
          accessibilityLabel={t.pair.understandUnencrypted}
        >
          <View
            style={[
              styles.checkboxBox,
              {
                borderColor: colors.danger,
                backgroundColor: acknowledgedUnencrypted
                  ? colors.danger
                  : "transparent",
              },
            ]}
          >
            {acknowledgedUnencrypted ? (
              <Text style={{ color: "#ffffff", fontSize: 12, fontWeight: "bold" }}>
                ✓
              </Text>
            ) : null}
          </View>
          <Text
            style={[
              styles.checkboxText,
              typography.caption,
              { color: colors.danger, fontWeight: "600", flex: 1 },
            ]}
          >
            {t.pair.understandUnencrypted}
          </Text>
        </TouchableOpacity>
      ) : null}

      {/* Port */}
      <View style={styles.inputGroup}>
        <Text
          style={[
            styles.label,
            typography.caption,
            { color: colors.textSecondary },
          ]}
        >
          {t.pair.portLabel}
        </Text>
        <TextInput
          style={[
            styles.input,
            typography.body,
            {
              backgroundColor: colors.surfaceSubtle,
              color: colors.text,
              borderColor: colors.border,
            },
          ]}
          placeholder="8765"
          placeholderTextColor={colors.textSecondary}
          value={port}
          onChangeText={setPort}
          keyboardType="numeric"
          accessibilityLabel={t.pair.portLabel}
          testID="input-port"
        />
      </View>

      {/* Code */}
      <View style={styles.inputGroup}>
        <Text
          style={[
            styles.label,
            typography.caption,
            { color: colors.textSecondary },
          ]}
        >
          {t.pair.pairingCodeLabel}
        </Text>
        <TextInput
          style={[
            styles.input,
            typography.body,
            {
              backgroundColor: colors.surfaceSubtle,
              color: colors.text,
              borderColor: colors.border,
            },
          ]}
          placeholder="ABCD-EFGH"
          placeholderTextColor={colors.textSecondary}
          value={code}
          onChangeText={setCode}
          autoCapitalize="characters"
          autoCorrect={false}
          accessibilityLabel="Pairing Code"
          testID="input-code"
        />
      </View>

      {/* Device Name */}
      <View style={styles.inputGroup}>
        <Text
          style={[
            styles.label,
            typography.caption,
            { color: colors.textSecondary },
          ]}
        >
          {t.pair.deviceNameInputLabel}
        </Text>
        <TextInput
          style={[
            styles.input,
            typography.body,
            {
              backgroundColor: colors.surfaceSubtle,
              color: colors.text,
              borderColor: colors.border,
            },
          ]}
          placeholder="Kim's Phone"
          placeholderTextColor={colors.textSecondary}
          value={deviceName}
          onChangeText={setDeviceName}
          accessibilityLabel={t.pair.deviceNameInputLabel}
          testID="input-device-name"
        />
      </View>

      {error ? (
        <Text
          style={[
            styles.errorText,
            typography.caption,
            { color: colors.danger, marginVertical: spacing.sm },
          ]}
        >
          {error}
        </Text>
      ) : null}

      {countdown > 0 ? (
        <Text
          style={[
            styles.countdownText,
            typography.caption,
            { color: colors.warning, marginBottom: spacing.sm },
          ]}
        >
          {t.pair.tooManyWrongCodes(countdown)}
        </Text>
      ) : null}

      <Button
        title={countdown > 0 ? t.pair.waitSeconds(countdown) : t.pair.pairDevice}
        onPress={handleSubmit}
        disabled={!isFormValid || countdown > 0}
        loading={isLoading}
        testID="btn-pair"
      />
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
  inputGroup: {
    marginBottom: 14,
  },
  label: {
    marginBottom: 4,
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
  checkboxText: {
    fontSize: 13,
  },
  errorText: {
    textAlign: "left",
  },
  countdownText: {
    textAlign: "center",
    fontWeight: "600",
  },
});
