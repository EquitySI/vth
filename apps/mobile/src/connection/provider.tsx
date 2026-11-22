import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { connectionStore, type Pairing } from "./store";
import { createHttpTransport, formatBaseUrl } from "../api/http";
import {
  pair as apiPair,
  me as apiMe,
  unpair as apiUnpair,
  type ServerInfo,
  type Target,
} from "../api/pairing";
import type { Transport } from "../api/transport";
import { RemoteError } from "../api/errors";
import type { ConnectionState } from "./machine";

export type SafePairing = Omit<Pairing, "token">;

export interface ConnectionContextValue {
  state: ConnectionState;
  pairing: SafePairing | null;
  server: ServerInfo | null;
  error: string | null;
  transport: Transport | null;
  pair: (
    target: Target,
    code: string,
    deviceName: string,
    platform: "ios" | "android"
  ) => Promise<void>;
  unpair: () => Promise<void>;
  retry: () => Promise<void>;
}

const ConnectionContext = createContext<ConnectionContextValue | null>(null);

export function ConnectionProvider({
  children,
  fetchFn,
}: {
  children: React.ReactNode;
  fetchFn?: typeof fetch;
}) {
  const [state, setState] = useState<ConnectionState>("checking");
  const [internalPairing, setInternalPairing] = useState<Pairing | null>(null);
  const [server, setServer] = useState<ServerInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleUnauthorized = useCallback(async () => {
    await connectionStore.clear();
    setInternalPairing(null);
    setServer(null);
    setState("unauthorized");
    setTimeout(() => {
      setState("unpaired");
    }, 0);
  }, []);

  const transport = useMemo(() => {
    if (!internalPairing) return null;
    return createHttpTransport({
      baseUrl: formatBaseUrl(
        internalPairing.scheme,
        internalPairing.host,
        internalPairing.port
      ),
      getToken: () => internalPairing.token,
      onUnauthorized: handleUnauthorized,
      fetchFn,
    });
  }, [internalPairing, handleUnauthorized, fetchFn]);

  useEffect(() => {
    let mounted = true;

    connectionStore
      .load()
      .then(async (stored) => {
        if (!mounted) return;
        if (!stored) {
          setInternalPairing(null);
          setServer(null);
          setState("unpaired");
          return;
        }

        setInternalPairing(stored);
        try {
          const meRes = await apiMe(stored, { fetchFn });
          if (!mounted) return;
          setServer(meRes.server);
          setState("connected");
        } catch (err: any) {
          if (!mounted) return;
          if (err instanceof RemoteError && err.kind === "UNAUTHORIZED") {
            await handleUnauthorized();
          } else {
            setState("reconnecting");
            setError(err.message || "Failed to reach server");
          }
        }
      })
      .catch(() => {
        if (!mounted) return;
        setInternalPairing(null);
        setServer(null);
        setState("unpaired");
      });

    return () => {
      mounted = false;
    };
  }, [handleUnauthorized, fetchFn]);

  const pair = useCallback(
    async (
      target: Target,
      code: string,
      deviceName: string,
      platform: "ios" | "android"
    ) => {
      setState("checking");
      setError(null);

      // If an existing pairing exists, unpair old server first (Spec 6.10.1 replacement rule)
      if (internalPairing) {
        try {
          await apiUnpair(internalPairing, { timeoutMs: 5000, fetchFn });
        } catch {
          // ignore error when unpairing old server
        }
      }

      try {
        const pairRes = await apiPair(target, code, deviceName, platform, { fetchFn });
        const newPairing: Pairing = {
          scheme: target.scheme,
          host: target.host,
          port: target.port,
          fp: target.fp,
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

        // Verify with me()
        const meRes = await apiMe(newPairing, { fetchFn });
        setServer(meRes.server);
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
        await apiUnpair(internalPairing, { fetchFn });
      } catch {
        // ignore unpair network failure
      }
    }
    await connectionStore.clear();
    setInternalPairing(null);
    setServer(null);
    setState("unpaired");
  }, [internalPairing, fetchFn]);

  const retry = useCallback(async () => {
    if (!internalPairing) {
      setState("unpaired");
      return;
    }
    setState("checking");
    setError(null);
    try {
      const meRes = await apiMe(internalPairing, { fetchFn });
      setServer(meRes.server);
      setState("connected");
    } catch (err: any) {
      if (err instanceof RemoteError && err.kind === "UNAUTHORIZED") {
        await handleUnauthorized();
      } else {
        setState("reconnecting");
        setError(err.message || "Failed to reach server");
      }
    }
  }, [internalPairing, handleUnauthorized, fetchFn]);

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
      error,
      transport,
      pair,
      unpair,
      retry,
    }),
    [state, safePairing, server, error, transport, pair, unpair, retry]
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
