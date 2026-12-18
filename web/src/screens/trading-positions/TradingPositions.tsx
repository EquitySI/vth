import type { TradingApi } from "../../design/contract/trading";
import { useBook } from "../trading-shared/useBook";
import { TradingPositionsView } from "./TradingPositionsView";

// Positions reads the snapshot of each account (Spec 16 section 18.42).

const PARTS = { snapshot: true, orders: false, fills: false };

export function TradingPositions({ api, now, navigate }: { api: TradingApi; now: () => string; navigate: (address: string) => void }) {
  const book = useBook(api, now, PARTS);
  return (
    <TradingPositionsView
      state={book.state}
      onRetry={book.retry}
      onRetryAccount={book.reread}
      onAccounts={() => navigate("/live/accounts")}
      onOpenAccount={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key)}`)}
    />
  );
}
