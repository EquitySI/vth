import React, { useState, useEffect, useCallback, useRef } from "react";
import {
  View,
  Text,
  ScrollView,
  StyleSheet,
  Platform,
  KeyboardAvoidingView,
} from "react-native";
import { useRouter, useLocalSearchParams } from "expo-router";
import * as Linking from "expo-linking";
import * as Device from "expo-device";
import { useTheme } from "../../theme/ThemeProvider";
import { useConnection } from "../../connection/provider";
import { ManualForm } from "./ManualForm";
import { ConfirmPair } from "./ConfirmPair";
import { Scanner } from "./Scanner";
import {
  parsePairLink,
  INVALID_LINK_MESSAGE,
  UNSUPPORTED_TLS_MESSAGE,
} from "./link";
import type { Target } from "../../api/pairing";
import { RemoteError } from "../../api/errors";

export function PairScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ link?: string }>();
  const { colors, typography, spacing } = useTheme();
  const { pair, pairing, state, unauthorizedNotice, clearNotice } = useConnection();

  const [mode, setMode] = useState<"scan" | "manual">("scan");
  const [confirmTarget, setConfirmTarget] = useState<Target | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [confirmDeviceName, setConfirmDeviceName] = useState("");
  const [confirmServerName, setConfirmServerName] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryAfterS, setRetryAfterS] = useState(0);

  const handledLinkParamRef = useRef<string | null>(null);

  const handleIncomingLink = useCallback((rawUrl: string) => {
    clearNotice?.();
    setError(null);
    const parsed = parsePairLink(rawUrl);
    if (!parsed) {
      setError(INVALID_LINK_MESSAGE);
      return;
    }
    if (parsed.fp) {
      setError(UNSUPPORTED_TLS_MESSAGE);
      return;
    }

    const target: Target = {
      scheme: "http",
      host: parsed.host,
      port: parsed.port,
      fp: parsed.fp,
    };
    setConfirmTarget(target);
    setConfirmCode(parsed.code);
    setConfirmServerName(parsed.name);
    const defaultDeviceName =
      Device.deviceName || Device.modelName || "Mobile Remote";
    setConfirmDeviceName(defaultDeviceName);
  }, [clearNotice]);

  // Handle link passed via route params (e.g. from +native-intent)
  useEffect(() => {
    if (params.link && handledLinkParamRef.current !== params.link) {
      handledLinkParamRef.current = params.link;
      void Promise.resolve().then(() => {
        handleIncomingLink(params.link!);
      });
    }
  }, [params.link, handleIncomingLink]);

  // Handle deep links via expo-linking (cold start and warm events)
  useEffect(() => {
    Linking.getInitialURL().then((url) => {
      if (url && /^vtpair:\/\//i.test(url)) {
        handleIncomingLink(url);
      }
    });

    const subscription = Linking.addEventListener("url", (event) => {
      if (event.url && /^vtpair:\/\//i.test(event.url)) {
        handleIncomingLink(event.url);
      }
    });

    return () => {
      subscription.remove();
    };
  }, [handleIncomingLink]);

  const handleProceedManual = (
    target: Target,
    code: string,
    deviceName: string
  ) => {
    clearNotice?.();
    setError(null);
    setConfirmTarget(target);
    setConfirmCode(code);
    setConfirmDeviceName(deviceName);
    setConfirmServerName(null);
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
          setMode("manual");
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

        {error && !confirmTarget ? (
          <View
            style={[
              styles.errorBanner,
              { backgroundColor: colors.dangerBg, marginBottom: spacing.md },
            ]}
          >
            <Text
              style={[
                typography.caption,
                { color: colors.danger, fontWeight: "600", textAlign: "center" },
              ]}
              testID="pair-error"
            >
              {error}
            </Text>
          </View>
        ) : null}

        {confirmTarget ? (
          <ConfirmPair
            target={confirmTarget}
            code={confirmCode}
            deviceName={confirmDeviceName}
            serverName={confirmServerName}
            existingServerName={pairing?.serverName || null}
            onConfirm={handleConfirmPair}
            onBack={() => {
              setConfirmTarget(null);
              setError(null);
            }}
            isLoading={isLoading}
            error={error}
          />
        ) : mode === "scan" ? (
          <Scanner
            onScan={handleIncomingLink}
            onTypeInstead={() => {
              setError(null);
              setMode("manual");
            }}
            isLoading={isLoading}
          />
        ) : (
          <ManualForm
            onProceed={handleProceedManual}
            isLoading={isLoading}
            error={error}
            rateLimitRetryAfterS={retryAfterS}
            onScanPress={() => {
              setError(null);
              setMode("scan");
            }}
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
  errorBanner: {
    padding: 12,
    borderRadius: 8,
    width: "100%",
  },
});
