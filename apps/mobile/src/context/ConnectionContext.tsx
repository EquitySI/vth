import React, { createContext, useContext, useEffect, useState, useMemo, useCallback } from 'react';
import { Platform } from 'react-native';
import { connectionStore } from '../api/connectionStore';
import { createHttpTransport, Transport, TransportError } from '../api/transport';
import { pair as apiPair, me as apiMe, unpair as apiUnpair } from '../api/client';
import type { ConnectionInfo, ConnectionStatus, ServerInfo } from '../api/types';

interface ConnectionContextValue {
  status: ConnectionStatus;
  connection: ConnectionInfo | null;
  server: ServerInfo | null;
  error: string | null;
  isLoading: boolean;
  transport: Transport | null;
  pair: (host: string, port: number, code: string, deviceName?: string) => Promise<void>;
  unpair: () => Promise<void>;
  refresh: () => Promise<void>;
}

const ConnectionContext = createContext<ConnectionContextValue | null>(null);

export function ConnectionProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<ConnectionStatus>('unauthorized');
  const [connection, setConnection] = useState<ConnectionInfo | null>(null);
  const [server, setServer] = useState<ServerInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);

  const handleUnauthorized = useCallback(async () => {
    await connectionStore.clearConnection();
    setConnection(null);
    setServer(null);
    setStatus('unauthorized');
  }, []);

  const transport = useMemo(() => {
    if (!connection) return null;
    return createHttpTransport({
      baseUrl: `http://${connection.host}:${connection.port}`,
      getToken: () => connection.token,
      onUnauthorized: handleUnauthorized,
    });
  }, [connection, handleUnauthorized]);

  const refresh = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const conn = await connectionStore.getConnection();
      if (!conn) {
        setConnection(null);
        setServer(null);
        setStatus('unauthorized');
        setIsLoading(false);
        return;
      }
      setConnection(conn);

      try {
        const meData = await apiMe({ connection: conn });
        setServer(meData.server);
        setStatus('connected');
      } catch (err: any) {
        if (err instanceof TransportError && err.code === 'UNAUTHORIZED') {
          await handleUnauthorized();
        } else {
          // Server offline or network unreachable
          setStatus('offline');
          setError(err.message || 'Server unreachable');
        }
      }
    } catch {
      setStatus('unauthorized');
    } finally {
      setIsLoading(false);
    }
  }, [handleUnauthorized]);

  useEffect(() => {
    let active = true;
    const init = async () => {
      try {
        const conn = await connectionStore.getConnection();
        if (!active) return;
        if (!conn) {
          setConnection(null);
          setServer(null);
          setStatus('unauthorized');
          setIsLoading(false);
          return;
        }
        setConnection(conn);

        try {
          const meData = await apiMe({ connection: conn });
          if (!active) return;
          setServer(meData.server);
          setStatus('connected');
        } catch (err: any) {
          if (!active) return;
          if (err instanceof TransportError && err.code === 'UNAUTHORIZED') {
            await handleUnauthorized();
          } else {
            setStatus('offline');
            setError(err.message || 'Server unreachable');
          }
        }
      } catch {
        if (!active) return;
        setStatus('unauthorized');
      } finally {
        if (active) {
          setIsLoading(false);
        }
      }
    };

    void init();
    return () => {
      active = false;
    };
  }, [handleUnauthorized]);

  const pair = useCallback(
    async (host: string, port: number, code: string, deviceName?: string) => {
      setIsLoading(true);
      setError(null);
      try {
        const defaultName = Platform.OS === 'ios' ? 'iOS Remote' : 'Android Remote';
        const name = deviceName && deviceName.trim().length > 0 ? deviceName.trim() : defaultName;
        const platform = Platform.OS === 'ios' ? 'ios' : 'android';
        const res = await apiPair(host, port, code, name, platform);
        const newConn: ConnectionInfo = {
          host,
          port,
          token: res.token,
          deviceId: res.device_id,
          serverName: res.server.name,
          scope: res.scope,
        };
        setConnection(newConn);
        setServer(res.server);
        setStatus('connected');
      } catch (err: any) {
        setError(err.message || 'Pairing failed');
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    []
  );

  const unpair = useCallback(async () => {
    setIsLoading(true);
    try {
      await apiUnpair({ connection });
    } finally {
      await handleUnauthorized();
      setIsLoading(false);
    }
  }, [connection, handleUnauthorized]);

  const value = useMemo(
    () => ({
      status,
      connection,
      server,
      error,
      isLoading,
      transport,
      pair,
      unpair,
      refresh,
    }),
    [status, connection, server, error, isLoading, transport, pair, unpair, refresh]
  );

  return <ConnectionContext.Provider value={value}>{children}</ConnectionContext.Provider>;
}

export function useConnection(): ConnectionContextValue {
  const ctx = useContext(ConnectionContext);
  if (!ctx) {
    throw new Error('useConnection must be used within a ConnectionProvider');
  }
  return ctx;
}
