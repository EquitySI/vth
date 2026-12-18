import { useState } from "react";
import type { LogsApi } from "../../design/contract/trading";
import { TradingLogsView, type LogFilters } from "./TradingLogsView";
import { useLogs } from "./useLogs";

// Logs reads each account's trail on its own and keeps it up (Spec 16 section 18.43). It sends reads only.

export interface TradingLogsProps {
  api: LogsApi;
  now: () => string;
  navigate: (address: string) => void;
  filters: LogFilters;
  onFilters: (filters: LogFilters) => void;
}

export function TradingLogs({ api, now, navigate, filters, onFilters }: TradingLogsProps) {
  const logs = useLogs(api, now);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <TradingLogsView
      state={logs.state}
      filters={filters}
      open={open}
      onFilters={onFilters}
      onToggle={(id) => setOpen((was) => (was === id ? null : id))}
      onMore={logs.more}
      onRetry={logs.retry}
      onRetryAccount={logs.reread}
      onAccounts={() => navigate("/live/accounts")}
      onOpenAccount={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key)}`)}
    />
  );
}
