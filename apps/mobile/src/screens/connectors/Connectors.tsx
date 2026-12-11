import { useReducer } from "react";
import type { LiveApi } from "../../api/live";
import { useActive } from "../overview/useActive";
import { nowIso, unpaired, useRefreshOnReturn } from "../runs/useResearch";
import { useResource } from "../shared/resource";
import { ConnectorsView } from "./ConnectorsView";

// The container of S-18 on the app: reads the two commands the account center is built from when it opens, and again
// when the person comes back to it. Nothing is sent but reads.

export interface ConnectorsProps {
  /** Null while no PC is paired. */
  api: LiveApi | null;
  /** Open an account's detail. */
  onOpenAccount: (key: string) => void;
}

export function Connectors({ api, onOpenAccount }: ConnectorsProps) {
  const active = useActive();
  const list = useResource((signal) => (api ? api.list(signal) : unpaired()), { now: nowIso });
  const accounts = useResource((signal) => (api ? api.accounts(signal) : unpaired()), { now: nowIso, isEmpty: (rows) => rows.length === 0 });
  const [open, toggle] = useReducer((current: string | null, venue: string) => (current === venue ? null : venue), null);
  useRefreshOnReturn(active, () => {
    list.refresh();
    accounts.refresh();
  });
  return (
    <ConnectorsView
      list={list.state}
      accounts={accounts.state}
      open={open}
      onRetry={() => {
        if (list.state.data === null) {
          list.retry();
        }
        if (accounts.state.data === null || accounts.state.stale) {
          accounts.retry();
        }
      }}
      onToggle={toggle}
      onOpenAccount={onOpenAccount}
    />
  );
}
