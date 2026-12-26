import { useCallback, useEffect } from "react";
import type { LiveApi } from "../../api/live";
import { useActive } from "../shared/active";
import { useRefreshOnReturn } from "../shared/refresh";
import { useBook } from "../trading-shared/useBook";
import { useHalt } from "../trading-shared/useHalt";
import { TradingLiveView } from "./TradingLiveView";

export interface TradingLiveProps {
  /** Null while no PC is paired. */
  api: LiveApi | null;
  /** Where the accounts are, when more than one computer is paired: the Halt question names it. */
  computer?: string | undefined;
  /** The account that is open beside the list. */
  current?: string | undefined;
  /** Counts the halts of the account's own page: the list reads again when it changes. */
  halts?: number | undefined;
  onOpen: (key: string) => void;
  /** An account was halted from the list. */
  onHalted?: (() => void) | undefined;
}

// Live (S-43): the accounts read when the tab opens and every 30 s while it is in front, each account on its own
// (Spec 16 section 18.40). Halt is the one write; after it the accounts are read again.
export function TradingLive({ api, computer, current, halts = 0, onOpen, onHalted }: TradingLiveProps) {
  const active = useActive();
  const { state, halted, refresh, reread, retry } = useBook(api, active);
  useRefreshOnReturn(active, refresh);
  useEffect(() => {
    if (halts > 0) {
      refresh();
    }
  }, [halts, refresh]);
  const halt = useHalt(api, {
    computer,
    onHalted: useCallback(
      (key: string, at: string | null) => {
        halted(key, at);
        refresh();
        onHalted?.();
      },
      [halted, refresh, onHalted],
    ),
  });
  return <TradingLiveView state={state} halt={halt} current={current} onRetry={state.data === null ? retry : refresh} onReread={reread} onOpen={onOpen} />;
}
