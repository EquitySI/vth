import { useState, type ReactNode } from "react";
import { positionsBySymbol, type PositionsBySymbol } from "../../api/trading";
import type { TradingApi } from "../../design/contract/trading";
import { useResource, type Resource } from "../shared/resource";
import { useBook } from "../trading-shared/useBook";
import type { PositionFilters } from "./model";
import { TradingPositionsView } from "./TradingPositionsView";

// Positions (Spec 16 section 18.42). By account reads the snapshot of each account; by symbol asks the server for the
// sums (`connectors positions --by symbol`), which reads every snapshot itself, so the accounts are not read twice.

const SNAPSHOT = { snapshot: true, orders: false, fills: false };
const HEADS_ONLY = { snapshot: false, orders: false, fills: false };

/** By symbol is read again this often while it is open, as the accounts are. */
export const SYMBOLS_MS = 60_000;

export interface TradingPositionsProps {
  api: TradingApi;
  now: () => string;
  navigate: (address: string) => void;
  filters: PositionFilters;
  onFilters: (filters: PositionFilters) => void;
  /** `connectors positions --by symbol`; the tests pass their own. */
  bySymbol?: () => Promise<PositionsBySymbol>;
}

function SymbolsRead({ load, now, children }: { load: () => Promise<PositionsBySymbol>; now: () => string; children: (resource: Resource<PositionsBySymbol>) => ReactNode }) {
  const resource = useResource(() => load(), { now, refreshMs: SYMBOLS_MS });
  return <>{children(resource)}</>;
}

export function TradingPositions({ api, now, navigate, filters, onFilters, bySymbol = positionsBySymbol }: TradingPositionsProps) {
  const book = useBook(api, now, filters.by === "account" ? SNAPSHOT : HEADS_ONLY);
  const [toggled, setToggled] = useState<ReadonlySet<string>>(new Set());
  const toggle = (key: string) =>
    setToggled((current) => {
      const next = new Set(current);
      if (!next.delete(key)) {
        next.add(key);
      }
      return next;
    });
  const view = (symbols: Resource<PositionsBySymbol> | null) => (
    <TradingPositionsView
      state={book.state}
      symbols={symbols?.state ?? null}
      filters={filters}
      toggled={toggled}
      onFilters={(next) => {
        if (next.by !== filters.by) {
          setToggled(new Set());
        }
        onFilters(next);
      }}
      onToggle={toggle}
      onRetry={book.retry}
      onRetryAccount={book.reread}
      onRetrySymbols={() => symbols?.retry()}
      onAccounts={() => navigate("/live/accounts")}
      onOpenAccount={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key)}`)}
      fresh={book.changes.rows}
    />
  );
  return filters.by === "symbol" ? (
    <SymbolsRead load={bySymbol} now={now}>
      {view}
    </SymbolsRead>
  ) : (
    view(null)
  );
}
