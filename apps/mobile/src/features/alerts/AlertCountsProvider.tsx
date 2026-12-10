/**
 * The one poll of the alert counts (Spec 30 section 14.9, rules of 6.8).
 *
 * The app shell asks `alerts list --limit 0` when the app becomes active, every 30 s while it is
 * active and the connection is `connected`, and after every `alerts read` (`refresh()`). Nothing
 * runs in the background. The bell, the Home tab's badge and the Alerts screen read the same
 * counts through `useAlertCounts()`; none of them polls by itself.
 *
 * `FORBIDDEN_COMMAND` means the PC runs a vth without alerts: the state becomes `forbidden`, the
 * bell and the badge go away, and nothing asks again until the app restarts. The counts live in
 * memory only.
 */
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
import type { AlertsCounts } from "../../api/types";
import { useConnection } from "../../connection/provider";
import { createPollChain } from "../paper/polling";
import { isForbidden, listAlerts } from "./api";

export const COUNTS_POLL_MS = 30_000;

export type AlertCountsState = "loading" | "ready" | "error" | "forbidden";

/** Shared with NEXT-58 and NEXT-52: the same shape, the same single poll. */
export interface AlertCountsValue {
  counts: AlertsCounts | null;
  state: AlertCountsState;
  refresh(): Promise<void>;
}

const NOTHING: AlertCountsValue = {
  counts: null,
  state: "loading",
  refresh: async () => undefined,
};

const AlertCountsContext = createContext<AlertCountsValue>(NOTHING);

function useSafeConnection() {
  try {
    return useConnection();
  } catch {
    return null;
  }
}

function isActive(status: string | null | undefined): boolean {
  return status !== "background" && status !== "inactive";
}

export function AlertCountsProvider({ children }: { children: React.ReactNode }) {
  const connection = useSafeConnection();
  const transport = connection?.transport ?? null;
  const connected = connection?.state === "connected";

  const [counts, setCounts] = useState<AlertsCounts | null>(null);
  const [state, setState] = useState<AlertCountsState>("loading");
  const forbidden = useRef(false);
  const latest = useRef(0);
  const mounted = useRef(true);
  const current = useRef(transport);

  useEffect(() => {
    current.current = transport;
  }, [transport]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const fetchCounts = useCallback(async () => {
    if (!transport || forbidden.current) {
      return;
    }
    const mine = ++latest.current;
    try {
      const list = await listAlerts(transport, { unread: false, limit: 0 });
      if (!mounted.current || mine !== latest.current || current.current !== transport) {
        return;
      }
      setCounts({ unread: list.unread, worst: list.worst, newest: list.newest });
      setState("ready");
    } catch (error) {
      if (!mounted.current || mine !== latest.current || current.current !== transport) {
        return;
      }
      if (isForbidden(error)) {
        forbidden.current = true;
        setCounts(null);
        setState("forbidden");
        return;
      }
      // Keep the last counts: the badge shows them dimmed.
      setState("error");
    }
  }, [transport]);

  const running = transport !== null && connected && state !== "forbidden";

  useEffect(() => {
    if (!running) {
      return;
    }
    let status: string | null | undefined = AppState.currentState;
    const chain = createPollChain(fetchCounts, COUNTS_POLL_MS, {
      isFocused: () => true,
      isAppActive: () => isActive(status),
    });
    chain.start();
    const subscription = AppState.addEventListener("change", (next: AppStateStatus) => {
      status = next;
      chain.onAppStateChange(next);
    });
    return () => {
      chain.stop();
      subscription.remove();
    };
  }, [running, fetchCounts]);

  // Unpaired: forget what the last PC said (state adjusted while rendering, as React documents).
  const [owner, setOwner] = useState(transport);
  if (owner !== transport) {
    setOwner(transport);
    if (transport === null) {
      setCounts(null);
      setState((previous) => (previous === "forbidden" ? previous : "loading"));
    }
  }

  const value = useMemo<AlertCountsValue>(
    () => ({ counts, state, refresh: fetchCounts }),
    [counts, state, fetchCounts]
  );

  return <AlertCountsContext.Provider value={value}>{children}</AlertCountsContext.Provider>;
}

export function useAlertCounts(): AlertCountsValue {
  return useContext(AlertCountsContext);
}
