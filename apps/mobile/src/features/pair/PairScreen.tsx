import React, { useCallback, useEffect, useReducer, useRef } from "react";
import { View, Text, ScrollView, StyleSheet, Platform, KeyboardAvoidingView } from "react-native";
import { useRouter, useLocalSearchParams } from "expo-router";
import * as Linking from "expo-linking";
import * as Device from "expo-device";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { useConnection } from "../../connection/provider";
import { RemoteError } from "../../api/errors";
import { ManualForm } from "./ManualForm";
import { ConfirmPair } from "./ConfirmPair";
import { formatHostPort, normalizeCrockfordCode } from "./link";
import {
  canNext,
  initialPair,
  lockSeconds,
  onConfirmStep,
  pairReducer,
  type PairAction,
} from "./state";
import { usePairStrings } from "./strings";

/** What the answer of the pairing request does to the screen (Spec 30 section 12.8). */
function failureOf(err: unknown, fallback: string): PairAction {
  if (err instanceof RemoteError) {
    if (err.kind === "PAIR_RATE_LIMITED") {
      return { type: "locked", seconds: err.retryAfterS || 60 };
    }
    if (
      err.kind === "PAIR_CODE_INVALID" ||
      err.kind === "NETWORK" ||
      err.kind === "TIMEOUT"
    ) {
      return { type: "failed", failure: { kind: err.kind, message: "" } };
    }
  }
  const message = err instanceof Error && err.message ? err.message : fallback;
  return { type: "failed", failure: { kind: "VALIDATION", message } };
}

export function PairScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ link?: string }>();
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const s = usePairStrings();
  const { pair, pairing, state: connection, unauthorizedNotice, clearNotice } = useConnection();

  const [state, dispatch] = useReducer(pairReducer, undefined, () =>
    initialPair(Device.deviceName || Device.modelName || "Mobile Remote")
  );
  const sending = useRef(false);

  const handleIncomingLink = useCallback(
    (url: string) => {
      clearNotice?.();
      dispatch({ type: "link", url });
    },
    [clearNotice]
  );

  // The link passed through the route (from +native-intent)
  useEffect(() => {
    if (params.link) handleIncomingLink(params.link);
  }, [params.link, handleIncomingLink]);

  // Deep links via expo-linking (cold start and warm events)
  useEffect(() => {
    Linking.getInitialURL().then((url) => {
      if (url && /^vtpair:\/\//i.test(url)) handleIncomingLink(url);
    });
    const subscription = Linking.addEventListener("url", (event) => {
      if (event.url && /^vtpair:\/\//i.test(event.url)) handleIncomingLink(event.url);
    });
    return () => subscription.remove();
  }, [handleIncomingLink]);

  const locked = state.lock !== null;
  useEffect(() => {
    if (!locked) return;
    const timer = setInterval(() => dispatch({ type: "tick" }), 1000);
    return () => clearInterval(timer);
  }, [locked]);

  const handlePair = async () => {
    const { target } = state;
    const code = normalizeCrockfordCode(state.code);
    // One press sends one request.
    if (!target || !code || sending.current) return;
    sending.current = true;
    dispatch({ type: "pair" });
    try {
      await pair(
        {
          scheme: target.scheme,
          host: target.host,
          port: target.port,
          fp: target.fp ?? undefined,
        },
        code,
        state.device_name.trim(),
        Platform.OS === "ios" ? "ios" : "android"
      );
      dispatch({ type: "paired" });
      router.replace("/(tabs)");
    } catch (err) {
      dispatch(failureOf(err, t.pair.failedToPair));
    } finally {
      sending.current = false;
    }
  };

  const kind = state.error?.kind;
  const addressError =
    kind === "BAD_ADDRESS"
      ? state.error?.link
        ? s.badLink
        : s.badAddress
      : kind === "HTTPS_NO_FP"
        ? s.httpsNoFingerprint
        : null;
  const confirmError =
    state.target && (kind === "NETWORK" || kind === "TIMEOUT")
      ? s.unreachable(formatHostPort(state.target.host, state.target.port))
      : kind === "VALIDATION"
        ? (state.error?.message ?? null)
        : null;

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
          <Text style={[styles.centered, typography.title, styles.logo, { color: colors.primary }]}>
            Vector Trading Harness
          </Text>
          <Text
            style={[
              styles.centered,
              typography.body,
              { color: colors.textSecondary, marginTop: spacing.xs },
            ]}
          >
            {t.pair.subtitle}
          </Text>
        </View>

        {connection === "unauthorized" || unauthorizedNotice ? (
          <View
            style={[
              styles.notice,
              { backgroundColor: colors.dangerBg, marginVertical: spacing.md },
            ]}
          >
            <Text style={[typography.caption, { color: colors.danger, fontWeight: "600" }]}>
              {unauthorizedNotice || t.pair.unpairedNotice}
            </Text>
          </View>
        ) : null}

        {state.target && onConfirmStep(state) ? (
          <ConfirmPair
            target={{
              scheme: state.target.scheme,
              host: state.target.host,
              port: state.target.port,
              fp: state.target.fp ?? undefined,
            }}
            code={state.code}
            deviceName={state.device_name}
            onDeviceNameChange={(text) => dispatch({ type: "device-name", text })}
            serverName={state.target.name}
            existingServerName={pairing?.serverName ?? null}
            publicAck={state.public_ack}
            onPublicAck={(checked) => dispatch({ type: "ack", checked })}
            onConfirm={handlePair}
            onBack={() => dispatch({ type: "back" })}
            isLoading={state.step === "pairing" || state.step === "paired"}
            error={confirmError}
            lockSeconds={lockSeconds(state)}
          />
        ) : (
          <ManualForm
            address={state.address_text}
            code={state.code}
            deviceName={state.device_name}
            onAddressChange={(text) => dispatch({ type: "address", text })}
            onCodeChange={(text) => dispatch({ type: "code", text })}
            onDeviceNameChange={(text) => dispatch({ type: "device-name", text })}
            onNext={() => {
              clearNotice?.();
              dispatch({ type: "next" });
            }}
            canNext={canNext(state)}
            addressError={addressError}
            codeError={kind === "PAIR_CODE_INVALID" ? s.codeInvalid : null}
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
  centered: {
    textAlign: "center",
  },
  logo: {
    fontWeight: "700",
  },
  notice: {
    padding: 12,
    borderRadius: 8,
    width: "100%",
  },
});
