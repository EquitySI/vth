import { useState } from "react";
import type { LiveApi } from "../../api/live";
import { useRefreshOnReturn } from "../runs/useResearch";
import { useActive } from "../overview/useActive";
import { useBook } from "../trading-shared/useBook";
import { useHalt } from "../trading-shared/useHalt";
import { TradingLiveView } from "./TradingLiveView";

export interface TradingLiveProps {
  /** Null while no PC is paired. */
  api: LiveApi | null;
  /** Go to an address of the app. */
  navigate: (address: string) => void;
}

// Live (S-43): the accounts read when the tab opens and every 30 s while it is in front, each account on its own
// (Spec 16 section 18.40). Halt is the one write.
export function TradingLive({ api, navigate }: TradingLiveProps) {
  const active = useActive();
  const book = useBook(api, active);
  useRefreshOnReturn(active, book.refresh);
  const [halted, setHalted] = useState<string | null>(null);
  const halt = useHalt(api, (key, at) => {
    book.halted(key, at);
    setHalted(key);
  });
  return (
    <TradingLiveView
      state={book.state}
      halt={halt}
      halted={halted}
      onRetry={book.retry}
      onReread={book.reread}
      onAccounts={() => navigate("/connectors")}
      onOpen={(key) => navigate(`/connectors?account=${key}`)}
      onDismissHalted={() => setHalted(null)}
    />
  );
}
