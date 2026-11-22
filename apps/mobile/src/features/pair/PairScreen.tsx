import React, { useState } from "react";
import {
  View,
  Text,
  ScrollView,
  StyleSheet,
  Platform,
  KeyboardAvoidingView,
} from "react-native";
import { useRouter } from "expo-router";
import { useTheme } from "../../theme/ThemeProvider";
import { useConnection } from "../../connection/provider";
import { ManualForm } from "./ManualForm";
import { ConfirmPair } from "./ConfirmPair";
import type { Target } from "../../api/pairing";
import { RemoteError } from "../../api/errors";

export function PairScreen() {
  const router = useRouter();
  const { colors, typography, spacing } = useTheme();
  const { pair, pairing, state, unauthorizedNotice, clearNotice } = useConnection();

  const [confirmTarget, setConfirmTarget] = useState<Target | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [confirmDeviceName, setConfirmDeviceName] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryAfterS, setRetryAfterS] = useState(0);

  const handleProceed = (target: Target, code: string, deviceName: string) => {
    clearNotice();
    setError(null);
    setConfirmTarget(target);
    setConfirmCode(code);
    setConfirmDeviceName(deviceName);
  };

  const handleConfirmPair = async () => {
    if (!confirmTarget) return;
    setIsLoading(true);
    setError(null);

    try {
      const platform = Platform.OS === "ios" ? "ios" : "android";
      await pair(confirmTarget, confirmCode, confirmDeviceName, platform);
      router.replace("/(tabs)");
    } catch (err: any) {
      if (err instanceof RemoteError) {
        if (err.kind === "PAIR_RATE_LIMITED") {
          setRetryAfterS(err.retryAfterS || 60);
          setConfirmTarget(null); // return to manual form to show countdown
        }
        setError(err.message);
      } else {
        setError(err.message || "Failed to pair device");
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={[styles.container, { backgroundColor: colors.background }]}
    >
      <ScrollView
        contentContainerStyle={[styles.content, { padding: spacing.lg }]}
        keyboardShouldPersistTaps="handled"
      >
        <View style={styles.header}>
          <Text
            style={[
              styles.logoText,
              typography.title,
              { color: colors.primary, fontWeight: "700" },
            ]}
          >
            VectorTrading
          </Text>
          <Text
            style={[
              styles.subtitle,
              typography.body,
              { color: colors.textSecondary, marginTop: spacing.xs },
            ]}
          >
            Connect your phone as a remote for the PC server
          </Text>
        </View>

        {state === "unauthorized" || unauthorizedNotice ? (
          <View
            style={[
              styles.notice,
              { backgroundColor: colors.dangerBg, marginVertical: spacing.md },
            ]}
          >
            <Text
              style={[
                typography.caption,
                { color: colors.danger, fontWeight: "600" },
              ]}
            >
              {unauthorizedNotice || "This phone was unpaired on the PC. Pair it again."}
            </Text>
          </View>
        ) : null}

        {confirmTarget ? (
          <ConfirmPair
            target={confirmTarget}
            code={confirmCode}
            deviceName={confirmDeviceName}
            existingServerName={pairing?.serverName || null}
            onConfirm={handleConfirmPair}
            onBack={() => setConfirmTarget(null)}
            isLoading={isLoading}
            error={error}
          />
        ) : (
          <ManualForm
            onProceed={handleProceed}
            isLoading={isLoading}
            error={error}
            rateLimitRetryAfterS={retryAfterS}
          />
        )}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
    justifyContent: "center",
    alignItems: "center",
    maxWidth: 500,
    alignSelf: "center",
    width: "100%",
  },
  header: {
    alignItems: "center",
    marginBottom: 24,
  },
  logoText: {
    textAlign: "center",
  },
  subtitle: {
    textAlign: "center",
  },
  notice: {
    padding: 12,
    borderRadius: 8,
    width: "100%",
  },
});
