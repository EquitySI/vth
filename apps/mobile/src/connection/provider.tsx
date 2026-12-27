import { createContext, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { AppState } from "react-native";
import NetInfo from "@react-native-community/netinfo";
import type { MeResponse, ServerInfo, Target } from "../api/pairing";
import type { Transport } from "../api/transport";
import type { DiagnosticError } from "../features/settings/diagnostics";
import { Computers, type PairedComputer } from "./computers";
import { defaultJitter, type ConnectionState } from "./machine";
import type { Pairing } from "./store";

// The computers of this device for React (Spec 30 section 6.6). `state`, `pairing`, `server` and `transport` are those of the
// computer the app is on. A transport belongs to one computer for as long as it lives: after a switch this answers another
// one, and a page that asks a question keeps the one it was opened with.

export type SafePairing = Omit<Pairing, "token">;

export interface ConnectionContextValue {
  /** `unpaired`: the app is on no computer it has a key for. */
  state: ConnectionState;
  pairing: SafePairing | null;
  server: ServerInfo | null;
  meResponse: MeResponse | null;
  error: string | null;
  transport: Transport | null;
  /** The id of the computer the app is on, the same also when it is paired again; null when there is none. */
  computer: string | null;
  computers: readonly PairedComputer[];
  /** The id of the one that was just chosen, until it answered or the time for that is over. */
  opening: string | null;
  /** The secure store does not answer: what is paired is not known. */
  unreadable: boolean;
  recentErrors: readonly DiagnosticError[];
  /** Pairs with one more computer, or with one again, and answers its id and its name. */
  pair: (target: Target, code: string, deviceName: string, platform: "ios" | "android", signal?: AbortSignal) => Promise<{ id: string; name: string }>;
  /** The id of the paired computer that an address means; null for a new one. */
  known: (target: Target & { name?: string | null }) => string | null;
  /** Turns the app to a computer. */
  open: (id: string) => Promise<void>;
  forget: (id: string) => Promise<void>;
  rename: (id: string, name: string) => Promise<void>;
  /** Asks the computer the app is on now. */
  retry: () => Promise<void>;
  /** Reads the secure store again. */
  reload: () => Promise<void>;
}

const ConnectionContext = createContext<ConnectionContextValue | null>(null);

export interface ConnectionProviderProps {
  children: ReactNode;
  fetchFn?: typeof fetch;
  jitterFn?: () => number;
}

export function ConnectionProvider({ children, fetchFn, jitterFn = defaultJitter }: ConnectionProviderProps) {
  const [computers] = useState(() => new Computers({ fetchFn, jitter: jitterFn }));
  const view = useSyncExternalStore(computers.subscribe, computers.snapshot);

  useEffect(() => {
    let active = true;
    let online = true;
    void computers.start();
    const app = AppState.addEventListener("change", (next) => {
      active = next === "active";
      computers.live(active, online);
    });
    const network = NetInfo.addEventListener((next) => {
      online = next.isConnected ?? false;
      computers.live(active, online);
    });
    return () => {
      app.remove();
      network();
      computers.close();
    };
  }, [computers]);

  const link = computers.linkOf(view.current);
  const pairing = useMemo(() => {
    if (!link) {
      return null;
    }
    const { token: _token, ...safe } = link.pairing;
    return safe;
  }, [link]);

  const value = useMemo<ConnectionContextValue>(() => {
    const { current: id, phase } = view;
    const seen = link?.view;
    return {
      state: phase === "ready" ? (seen?.state ?? "unpaired") : "checking",
      pairing,
      server: seen?.me?.server ?? null,
      meResponse: seen?.me ?? null,
      error: seen?.error ?? null,
      transport: link?.transport ?? null,
      computer: id,
      computers: view.computers,
      opening: view.opening,
      unreadable: phase === "unreadable",
      recentErrors: view.recentErrors,
      pair: (...asked) => computers.pair(...asked),
      known: (target) => computers.known(target),
      open: (one) => computers.open(one),
      forget: (one) => computers.forget(one),
      rename: (one, name) => computers.rename(one, name),
      retry: () => computers.check(id),
      reload: () => computers.start(),
    };
  }, [computers, link, pairing, view]);

  return <ConnectionContext.Provider value={value}>{children}</ConnectionContext.Provider>;
}

export function useConnection(): ConnectionContextValue {
  const connection = useContext(ConnectionContext);
  if (!connection) {
    throw new Error("useConnection must be used within a ConnectionProvider");
  }
  return connection;
}
