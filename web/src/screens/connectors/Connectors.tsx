import { useEffect, useReducer, useState } from "react";
import type { ConnectorsApi } from "../../design/contract/connectors";
import { useResource } from "../shared/resource";
import { ConnectorsView } from "./ConnectorsView";
import { connectorsReducer, initialConnectorsUi, type StatusChange } from "./screen";

// The container of S-18: loads the two commands the account center is built from and applies the status changes the PC
// reports while the page is open. Add account goes to the venue's form on the Connectors page; Connect and Run health
// check open the account and start there. It gets the API and the clock as props, so it never imports a mock.

export interface ConnectorsProps {
  api: ConnectorsApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The account open beside the list (tablet). */
  selected?: string | undefined;
  compact?: boolean | undefined;
  /** The venue that starts open. */
  initialOpen?: string | undefined;
}

export function accountAddress(key: string, start?: "connect" | "health"): string {
  return `/live/accounts?account=${encodeURIComponent(key).replaceAll("%3A", ":")}${start ? `&start=${start}` : ""}`;
}

/** The venue's form on the Connectors page; none chosen starts on the first venue. */
export function addAddress(venue: string | null): string {
  return venue === null ? "/live/connectors?add=" : `/live/connectors?add=${encodeURIComponent(venue)}`;
}

export function Connectors({ api, now, navigate, selected, compact, initialOpen }: ConnectorsProps) {
  const list = useResource((signal) => api.list(signal), { now });
  const accounts = useResource((signal) => api.accounts(signal), { now, isEmpty: (rows) => rows.length === 0 });
  const { patch } = accounts;
  const [ui, dispatch] = useReducer(connectorsReducer, { ...initialConnectorsUi, open: initialOpen ?? null });
  const [changes, setChanges] = useState<StatusChange[]>([]);

  useEffect(
    () =>
      api.subscribe((event) => {
        patch((rows) =>
          rows.map((account) =>
            account.key === event.key ? { ...account, status: event.status, halted: event.halted, updated_at: event.updated_at } : account,
          ),
        );
        setChanges((earlier) => [...earlier, { key: event.key, status: event.status, at: event.updated_at }]);
      }),
    [api, patch],
  );

  return (
    <ConnectorsView
      list={list.state}
      accounts={accounts.state}
      ui={ui}
      changes={changes}
      selected={selected}
      compact={compact}
      onRetry={() => {
        if (list.state.data === null) {
          list.retry();
        }
        if (accounts.state.data === null || accounts.state.stale) {
          accounts.retry();
        }
      }}
      onToggle={(venue) => dispatch({ type: "toggle", venue })}
      onOpenAccount={(key) => navigate(accountAddress(key))}
      onConnect={(key) => navigate(accountAddress(key, "connect"))}
      onHealth={(key) => navigate(accountAddress(key, "health"))}
      onAdd={(venue) => navigate(addAddress(venue))}
    />
  );
}
