import { useState } from "react";
import { HaltSheet } from "../../components/halt/HaltSheet";
import type { AccountHead } from "../../design/contract/connectors";
import type { TradingApi } from "../../design/contract/trading";
import { useBook } from "../trading-shared/useBook";
import { TradingLiveView } from "./TradingLiveView";

// Live reads the snapshot and the open orders of each account: Spec 16 section 18.40. Halt asks first with the one halt
// sheet of the app, which sends `connectors halt KEY` once per confirmation and never resumes.

export interface TradingLiveProps {
  api: TradingApi;
  now: () => string;
  navigate: (address: string) => void;
  /** The halt was answered: the top bar and Home learn it without a read of their own. */
  onHalted: (head: AccountHead) => void;
}

const PARTS = { snapshot: true, orders: true, fills: false };

export function TradingLive({ api, now, navigate, onHalted }: TradingLiveProps) {
  const book = useBook(api, now, PARTS);
  const [asking, setAsking] = useState<string | null>(null);
  const [halted, setHalted] = useState<string | null>(null);
  const asked = book.state.data?.accounts.find((account) => account.key === asking) ?? null;
  return (
    <>
      <TradingLiveView
        state={book.state}
        halted={halted}
        onRetry={book.retry}
        onRetryAccount={book.reread}
        onAccounts={() => navigate("/live/accounts")}
        onOpen={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key)}`)}
        onHaltAsk={setAsking}
        onDismissHalted={() => setHalted(null)}
      />
      {asking ? (
        <HaltSheet
          account={asking}
          environment={asked?.environment}
          onDone={(answer) => {
            setAsking(null);
            if (answer) {
              onHalted(answer);
              setHalted(answer.key);
            }
          }}
        />
      ) : null}
    </>
  );
}
