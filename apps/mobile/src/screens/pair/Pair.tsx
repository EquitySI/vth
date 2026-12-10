import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { Platform } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import * as Linking from "expo-linking";
import * as Device from "expo-device";
import { RemoteError } from "../../api/errors";
import { normalizeFingerprint } from "../../api/tls";
import { getEncryptionBadge } from "../../connection/address";
import { useConnection } from "../../connection/provider";
import { formatHostPort, normalizeCrockfordCode } from "../../features/pair/link";
import {
  canNext,
  initialPair,
  lockSeconds,
  onConfirmStep,
  pairReducer,
  validDeviceName,
  type PairAction,
} from "../../features/pair/state";
import { usePairStrings } from "../../features/pair/strings";
import { useI18n } from "../../i18n";
import { PairView } from "./PairView";

// S-30: Pair with a PC. Holds the state of features/pair/state.ts, sends the confirmed request once, and
// counts a lock down. Nothing is sent before Pair; the code goes to the confirmed address only.

/** What the answer of the pairing request does to the screen (Spec 30 section 12.8). */
function failureOf(err: unknown, fallback: string): PairAction {
  if (err instanceof RemoteError) {
    if (err.kind === "PAIR_RATE_LIMITED") {
      return { type: "locked", seconds: err.retryAfterS || 60 };
    }
    if (err.kind === "PAIR_CODE_INVALID" || err.kind === "NETWORK" || err.kind === "TIMEOUT") {
      return { type: "failed", failure: { kind: err.kind, message: "" } };
    }
  }
  const message = err instanceof Error && err.message ? err.message : fallback;
  return { type: "failed", failure: { kind: "VALIDATION", message } };
}

export function Pair() {
  const router = useRouter();
  const params = useLocalSearchParams<{ link?: string }>();
  const { t } = useI18n();
  const s = usePairStrings();
  const { pair, pairing, state: connection, unauthorizedNotice, clearNotice } = useConnection();

  const [state, dispatch] = useReducer(pairReducer, undefined, () =>
    initialPair(Device.deviceName || Device.modelName || "Mobile Remote"),
  );
  // The tick of the fingerprint comparison belongs to one address: a new address or link clears it.
  const [fingerprintConfirmed, setFingerprintConfirmed] = useState(false);
  const sending = useRef(false);

  const send = useCallback((action: PairAction) => {
    if (action.type === "address" || action.type === "link" || action.type === "back") {
      setFingerprintConfirmed(false);
    }
    dispatch(action);
  }, []);

  const handleIncomingLink = useCallback(
    (url: string) => {
      clearNotice?.();
      send({ type: "link", url });
    },
    [clearNotice, send],
  );

  // The link passed through the route (from +native-intent).
  useEffect(() => {
    if (params.link) handleIncomingLink(params.link);
  }, [params.link, handleIncomingLink]);

  // Deep links via expo-linking (cold start and warm events).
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

  const target = state.target;
  const fingerprint = target?.scheme === "https" && target.fp ? normalizeFingerprint(target.fp) : null;
  const seconds = lockSeconds(state);
  const badge = target ? getEncryptionBadge(target.host, target.scheme, target.fp ?? undefined) : null;
  const canPair =
    target !== null &&
    normalizeCrockfordCode(state.code) !== null &&
    validDeviceName(state.device_name) &&
    seconds === 0 &&
    (target.scheme !== "https" || (fingerprint !== null && fingerprintConfirmed)) &&
    (!badge?.requiresConfirm || state.public_ack);
  const busy = state.step === "pairing" || state.step === "paired";

  const handlePair = async () => {
    const code = normalizeCrockfordCode(state.code);
    // One press sends one request; a disabled Pair sends none.
    if (!target || !code || sending.current || !canPair || busy) return;
    sending.current = true;
    dispatch({ type: "pair" });
    try {
      await pair(
        { scheme: target.scheme, host: target.host, port: target.port, fp: target.fp ?? undefined },
        code,
        state.device_name.trim(),
        Platform.OS === "ios" ? "ios" : "android",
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
    target && (kind === "NETWORK" || kind === "TIMEOUT")
      ? s.unreachable(formatHostPort(target.host, target.port))
      : kind === "VALIDATION"
        ? (state.error?.message ?? null)
        : null;
  const notice =
    connection === "unauthorized" || unauthorizedNotice
      ? unauthorizedNotice || t.pair.unpairedNotice
      : null;

  return (
    <PairView
      state={state}
      notice={notice}
      replaces={pairing?.serverName ?? null}
      lockSeconds={seconds}
      fingerprint={fingerprint}
      fingerprintConfirmed={fingerprintConfirmed}
      canPair={canPair}
      canNext={canNext(state)}
      addressError={addressError}
      codeError={kind === "PAIR_CODE_INVALID" ? s.codeInvalid : null}
      confirmError={confirmError}
      busy={busy}
      confirming={onConfirmStep(state)}
      onAddress={(text) => send({ type: "address", text })}
      onCode={(text) => send({ type: "code", text })}
      onDeviceName={(text) => send({ type: "device-name", text })}
      onAck={(checked) => send({ type: "ack", checked })}
      onFingerprintConfirmed={setFingerprintConfirmed}
      onNext={() => {
        clearNotice?.();
        send({ type: "next" });
      }}
      onBack={() => send({ type: "back" })}
      onPair={handlePair}
    />
  );
}
