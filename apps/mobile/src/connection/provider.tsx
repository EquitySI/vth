import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { AppState, type AppStateStatus } from "react-native";
import NetInfo, { type NetInfoState } from "@react-native-community/netinfo";
import { connectionStore, type Pairing } from "./store";
import { createHttpTransport, formatBaseUrl } from "../api/http";
import {
  pair as apiPair,
  me as apiMe,
  unpair as apiUnpair,
  type ServerInfo,
  type MeResponse,
  type Target,
} from "../api/pairing";
import type { Transport } from "../api/transport";
import { RemoteError } from "../api/errors";
import { normalizeFingerprint } from "../api/tls";
import {
  defaultJitter,
  getRetryDelay,
  shouldAutoRetry,
  type ConnectionState,
} from "./machine";
import { HEALTH_CHECK_INTERVAL_MS, HEALTH_CHECK_TIMEOUT_MS } from "./health";
import type { DiagnosticError } from "../features/settings/diagnostics";

export type SafePairing = Omit<Pairing, "token">;

export interface ConnectionContextValue {
  state: ConnectionState;
  pairing: SafePairing | null;
  server: ServerInfo | null;
  meResponse: MeResponse | null;
  error: string | null;
  recentErrors: DiagnosticError[];
  unauthorizedNotice: string | null;
  transport: Transport | null;
  pair: (
    target: Target,
    code: string,
    deviceName: string,
    platform: "ios" | "android"
  ) => Promise<void>;
  unpair: () => Promise<void>;
  retry: () => Promise<void>;
  clearNotice: () => void;
}

const ConnectionContext = createContext<ConnectionContextValue | null>(null);

export interface ConnectionProviderProps {
  children: React.ReactNode;
  fetchFn?: typeof fetch;
  jitterFn?: () => number;
}

export function ConnectionProvider({
  children,
  fetchFn,
  jitterFn = defaultJitter,
}: ConnectionProviderProps) {
  const [state, setState] = useState<ConnectionState>("checking");
  const [internalPairing, setInternalPairing] = useState<Pairing | null>(null);
  const [server, setServer] = useState<ServerInfo | null>(null);
  const [meResponse, setMeResponse] = useState<MeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failureCount, setFailureCount] = useState<number>(0);
  const [recentErrors, setRecentErrors] = useState<DiagnosticError[]>([]);
  const [unauthorizedNotice, setUnauthorizedNotice] = useState<string | null>(null);
  const [appState, setAppState] = useState<string>("active");
  const [isOnline, setIsOnline] = useState<boolean>(true);
  // The PC presented another certificate: unreachable at once, no timer retries (Spec 30 5.9.4 point 5).
  const [certificateFailed, setCertificateFailed] = useState<boolean>(false);
  const jitterFnRef = useRef<() => number>(jitterFn);

  useEffect(() => {
    jitterFnRef.current = jitterFn;
  }, [jitterFn]);

  const recordError = useCallback(
    (kind: string, code: string, command: string | string[]) => {
      const errItem: DiagnosticError = {
        time: new Date().toISOString(),
        kind,
        code,
        command,
      };
      setRecentErrors((prev) => [...prev.slice(-9), errItem]);
    },
    []
  );

  const handleUnauthorized = useCallback(async () => {
    try {
      await connectionStore.clear();
    } catch {
      // ignore
    }
    setInternalPairing(null);
    setServer(null);
    setMeResponse(null);
    setFailureCount(0);
    setUnauthorizedNotice("This phone was unpaired on the PC. Pair it again.");
    setState("unauthorized");
    setTimeout(() => {
      setState("unpaired");
    }, 0);
  }, []);

  const failWithCertificate = useCallback((err: RemoteError) => {
    setError(err.message);
    setCertificateFailed(true);
    setFailureCount((prev) => prev + 1);
    setState("unreachable");
  }, []);

  const checkConnection = useCallback(
    async (pairing: Pairing) => {
      setState("checking");
      setError(null);
      setCertificateFailed(false);

      try {
        const res = await apiMe(pairing, { timeoutMs: 10000, fetchFn });
        setServer(res.server);
        setMeResponse(res);
        setFailureCount(0);
        setState("connected");
      } catch (err: any) {
        if (err instanceof RemoteError && err.kind === "UNAUTHORIZED") {
          await handleUnauthorized();
        } else if (err instanceof RemoteError && err.kind === "CERTIFICATE") {
          recordError(err.kind, err.kind, "me");
          failWithCertificate(err);
        } else {
          recordError(
            err instanceof RemoteError ? err.kind : "NETWORK",
            err instanceof RemoteError ? err.details?.code || err.kind : "NETWORK_ERROR",
            "me"
          );
          setError(err.message || "Failed to reach server");
          setFailureCount((prev) => {
            const next = prev + 1;
            setState(next >= 5 ? "unreachable" : "reconnecting");
            return next;
          });
        }
      }
    },
    [fetchFn, handleUnauthorized, recordError, failWithCertificate]
  );

  const onCommandSuccess = useCallback(() => {
    setCertificateFailed(false);
    setFailureCount((prev) => (prev > 0 ? 0 : prev));
    setState((prev) => (prev !== "connected" && prev !== "unpaired" ? "connected" : prev));
  }, []);

  const onTransportFailure = useCallback(
    (err: RemoteError, argv?: string[]) => {
      const cmdPath = argv && argv.length > 0 ? argv : "cli";
      recordError(err.kind, err.details?.code || err.kind, cmdPath);

      if (err.kind === "CERTIFICATE") {
        setError(err.message);
        setCertificateFailed(true);
        setFailureCount((prev) => prev + 1);
        setState((prevState) => (prevState === "unpaired" ? prevState : "unreachable"));
        return;
      }

      setFailureCount((prev) => {
        const next = prev + 1;
        setState((prevState) => {
          if (prevState === "connected") {
            return next >= 5 ? "unreachable" : "reconnecting";
          }
          return prevState;
        });
        return next;
      });
    },
    [recordError]
  );

  const transport = useMemo(() => {
    if (!internalPairing) return null;
    return createHttpTransport({
      baseUrl: formatBaseUrl(
        internalPairing.scheme,
        internalPairing.host,
        internalPairing.port
      ),
      getToken: () => internalPairing.token,
      fp: internalPairing.fp,
      onUnauthorized: handleUnauthorized,
      onCommandSuccess,
      onTransportFailure,
      fetchFn,
    });
  }, [internalPairing, handleUnauthorized, onCommandSuccess, onTransportFailure, fetchFn]);

  // Initial load
  useEffect(() => {
    let mounted = true;

    connectionStore
      .load()
      .then(async (stored) => {
        if (!mounted) return;
        if (!stored) {
          setInternalPairing(null);
          setServer(null);
          setMeResponse(null);
          setState("unpaired");
          return;
        }

        setInternalPairing(stored);
        await checkConnection(stored);
      })
      .catch(() => {
        if (!mounted) return;
        setInternalPairing(null);
        setServer(null);
        setMeResponse(null);
        setState("unpaired");
      });

    return () => {
      mounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Health ping and retry loop (Spec 6.6)
  useEffect(() => {
    if (!internalPairing || appState !== "active" || !isOnline) {
      return;
    }

    if (state === "connected") {
      let cancelled = false;
      let timer: ReturnType<typeof setTimeout>;

      const ping = async () => {
        try {
          const res = await apiMe(internalPairing, {
            timeoutMs: HEALTH_CHECK_TIMEOUT_MS,
            fetchFn,
          });
          if (!cancelled) {
            setServer(res.server);
            setMeResponse(res);
            setFailureCount(0);
            setCertificateFailed(false);
            timer = setTimeout(ping, HEALTH_CHECK_INTERVAL_MS);
          }
        } catch (err: any) {
          if (!cancelled) {
            if (err instanceof RemoteError && err.kind === "UNAUTHORIZED") {
              await handleUnauthorized();
            } else if (err instanceof RemoteError && err.kind === "CERTIFICATE") {
              recordError(err.kind, err.kind, "me");
              failWithCertificate(err);
            } else {
              recordError(
                err instanceof RemoteError ? err.kind : "NETWORK",
                err instanceof RemoteError
                  ? err.details?.code || err.kind
                  : "NETWORK_ERROR",
                "me"
              );
              setFailureCount((prev) => {
                const next = prev + 1;
                setState(next >= 5 ? "unreachable" : "reconnecting");
                return next;
              });
            }
          }
        }
      };

      timer = setTimeout(ping, HEALTH_CHECK_INTERVAL_MS);

      return () => {
        cancelled = true;
        clearTimeout(timer);
      };
    }

    if (shouldAutoRetry({ state, failureCount, certificate: certificateFailed || undefined })) {
      const delayMs = getRetryDelay(failureCount || 1, jitterFnRef.current);
      const timer = setTimeout(async () => {
        try {
          const res = await apiMe(internalPairing, {
            timeoutMs: HEALTH_CHECK_TIMEOUT_MS,
            fetchFn,
          });
          setServer(res.server);
          setMeResponse(res);
          setFailureCount(0);
          setError(null);
          setState("connected");
        } catch (err: any) {
          if (err instanceof RemoteError && err.kind === "UNAUTHORIZED") {
            await handleUnauthorized();
          } else if (err instanceof RemoteError && err.kind === "CERTIFICATE") {
            recordError(err.kind, err.kind, "me");
            failWithCertificate(err);
          } else {
            recordError(
              err instanceof RemoteError ? err.kind : "NETWORK",
              err instanceof RemoteError ? err.details?.code || err.kind : "NETWORK_ERROR",
              "me"
            );
            setFailureCount((prev) => {
              const next = prev + 1;
              setState(next >= 5 ? "unreachable" : "reconnecting");
              return next;
            });
          }
        }
      }, delayMs);

      return () => clearTimeout(timer);
    }
  }, [
    state,
    failureCount,
    internalPairing,
    appState,
    isOnline,
    fetchFn,
    handleUnauthorized,
    recordError,
    failWithCertificate,
    certificateFailed,
  ]);

  // AppState listener (Spec 6.6: active -> checking at once; background -> stop timers)
  useEffect(() => {
    const subscription = AppState.addEventListener(
      "change",
      (nextAppState: AppStateStatus) => {
        setAppState((prev) => {
          const current = prev || "active";
          if (
            Boolean(current.match(/inactive|background/)) &&
            nextAppState === "active"
          ) {
            if (internalPairing && state !== "unpaired") {
              void checkConnection(internalPairing);
            }
          }
          return nextAppState;
        });
      }
    );

    return () => {
      subscription.remove();
    };
  }, [internalPairing, state, checkConnection]);

  // NetInfo listener (Spec 6.6: offline -> offline state; online -> checking at once)
  useEffect(() => {
    const unsubscribe = NetInfo.addEventListener((netState: NetInfoState) => {
      const connected = netState.isConnected ?? false;
      setIsOnline((prev) => {
        if (!prev && connected) {
          if (internalPairing && state !== "unpaired") {
            void checkConnection(internalPairing);
          }
        }
        return connected;
      });

      if (!connected) {
        setState("offline");
      }
    });

    return () => {
      unsubscribe();
    };
  }, [internalPairing, state, checkConnection]);

  const pair = useCallback(
    async (
      target: Target,
      code: string,
      deviceName: string,
      platform: "ios" | "android"
    ) => {
      setState("checking");
      setError(null);
      setCertificateFailed(false);
      setUnauthorizedNotice(null);

      // Replacement rule (Spec 6.10.1): unpair previous server if exists
      if (internalPairing) {
        try {
          await apiUnpair(internalPairing, { timeoutMs: 5000, fetchFn });
        } catch {
          // ignore
        }
      }

      try {
        const pairRes = await apiPair(target, code, deviceName, platform, { fetchFn });
        const newPairing: Pairing = {
          scheme: target.scheme,
          host: target.host,
          port: target.port,
          fp:
            target.scheme === "https" && target.fp
              ? (normalizeFingerprint(target.fp) ?? undefined)
              : undefined,
          token: pairRes.token,
          deviceId: pairRes.device_id,
          deviceName: deviceName.trim(),
          serverName: pairRes.server.name,
          serverVersion: pairRes.server.version,
          homeLabel: pairRes.server.home_label,
          pairedAt: new Date().toISOString(),
        };

        await connectionStore.save(newPairing);
        setInternalPairing(newPairing);

        const meRes = await apiMe(newPairing, { fetchFn });
        setServer(meRes.server);
        setMeResponse(meRes);
        setFailureCount(0);
        setState("connected");
      } catch (err: any) {
        setError(err.message || "Pairing failed");
        setState("unpaired");
        throw err;
      }
    },
    [internalPairing, fetchFn]
  );

  const unpair = useCallback(async () => {
    if (internalPairing) {
      try {
        await apiUnpair(internalPairing, { fetchFn, timeoutMs: 5000 });
      } catch {
        // ignore unpair network failure
      }
    }
    try {
      await connectionStore.clear();
    } catch {
      // ignore
    }
    setInternalPairing(null);
    setServer(null);
    setMeResponse(null);
    setFailureCount(0);
    setCertificateFailed(false);
    setUnauthorizedNotice(null);
    setState("unpaired");
  }, [internalPairing, fetchFn]);

  const retry = useCallback(async () => {
    if (!internalPairing) {
      setState("unpaired");
      return;
    }
    await checkConnection(internalPairing);
  }, [internalPairing, checkConnection]);

  const clearNotice = useCallback(() => {
    setUnauthorizedNotice(null);
  }, []);

  const safePairing: SafePairing | null = useMemo(() => {
    if (!internalPairing) return null;
    const { token: _token, ...safe } = internalPairing;
    return safe;
  }, [internalPairing]);

  const contextValue: ConnectionContextValue = useMemo(
    () => ({
      state,
      pairing: safePairing,
      server,
      meResponse,
      error,
      recentErrors,
      unauthorizedNotice,
      transport,
      pair,
      unpair,
      retry,
      clearNotice,
    }),
    [
      state,
      safePairing,
      server,
      meResponse,
      error,
      recentErrors,
      unauthorizedNotice,
      transport,
      pair,
      unpair,
      retry,
      clearNotice,
    ]
  );

  return (
    <ConnectionContext.Provider value={contextValue}>
      {children}
    </ConnectionContext.Provider>
  );
}

export function useConnection(): ConnectionContextValue {
  const ctx = useContext(ConnectionContext);
  if (!ctx) {
    throw new Error("useConnection must be used within a ConnectionProvider");
  }
  return ctx;
}
