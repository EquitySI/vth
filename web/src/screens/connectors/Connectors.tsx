import { useEffect, useMemo, useReducer, useState } from "react";
import type { ConnectorsApi } from "../../design/contract/connectors";
import type { PluginInstallApi } from "../shared/PluginInstalls";
import { useResource } from "../shared/resource";
import type { ConnectorVenuesApi } from "./venues/api";
import { firstMissing } from "./venues/venues";
import { AddConnectionFlow } from "./venues/AddConnectionFlow";
import { RemoveAccount } from "./RemoveAccount";
import { ConnectorsView } from "./ConnectorsView";
import { connectorsReducer, initialConnectorsUi, type StatusChange } from "./screen";

// The container of S-18: loads the two commands the account center is built from and applies the status changes the PC
// reports while the page is open. Add account opens the Add connection dialog over the accounts (`?add=<venue>`, the
// same flow as the Connectors page); Connect and Run health check open the account and start there. It gets the API and the clock as props, so it never imports a mock.

export interface ConnectorsProps {
  api: ConnectorsApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string, options?: { replace?: boolean }) => void;
  /** The venue that starts open. */
  initialOpen?: string | undefined;
  /** The venue the address asks to add an account on (`?add=`): "" for none chosen yet, null for no dialog. */
  adding?: string | null | undefined;
  /** The venues and the add flow's calls; left out, Add account goes to the Connectors page. */
  venuesApi?: ConnectorVenuesApi | undefined;
  installs?: PluginInstallApi | undefined;
  /** An account was added or removed here: what counts the accounts elsewhere reads them again. */
  onChanged?: (() => void) | undefined;
}

/** An account's page; `&connect=1` or `&health=1` runs Connect or the health check once as it opens. */
export function accountAddress(key: string, start?: "connect" | "health"): string {
  return `/live/accounts?account=${encodeURIComponent(key).replaceAll("%3A", ":")}${start ? `&${start}=1` : ""}`;
}

/** The venue's form on the Connectors page; none chosen starts on the first venue. */
export function addAddress(venue: string | null): string {
  return venue === null ? "/live/connectors?add=" : `/live/connectors?add=${encodeURIComponent(venue)}`;
}

/** The Add connection dialog over the accounts: `/live/accounts?add=<venue>`, `?add=` with none chosen yet. */
export function accountsAddAddress(venue: string | null): string {
  return venue === null ? "/live/accounts" : `/live/accounts?add=${encodeURIComponent(venue)}`;
}

export function Connectors({ api, now, navigate, initialOpen, adding = null, venuesApi, installs, onChanged }: ConnectorsProps) {
  const list = useResource((signal) => api.list(signal), { now });
  const accounts = useResource((signal) => api.accounts(signal), { now, isEmpty: (rows) => rows.length === 0 });
  const { patch } = accounts;
  const [ui, dispatch] = useReducer(connectorsReducer, { ...initialConnectorsUi, open: initialOpen ?? null });
  const [removing, setRemoving] = useState<string | null>(null);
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
    <>
      <ConnectorsView
        list={list.state}
        accounts={accounts.state}
        ui={ui}
        changes={changes}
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
        onRemove={setRemoving}
        onAdd={(venue) => navigate(venuesApi ? accountsAddAddress(venue ?? "") : addAddress(venue))}
      />
      {removing !== null ? (
        <RemoveAccount
          account={removing}
          onRemoved={() => {
            patch((rows) => rows.filter((account) => account.key !== removing));
            setRemoving(null);
            onChanged?.();
          }}
          onClose={() => setRemoving(null)}
        />
      ) : null}
      {venuesApi && adding !== null ? (
        <AccountsAdd
          api={venuesApi}
          now={now}
          adding={adding}
          navigate={navigate}
          installs={installs}
          onMade={() => {
            accounts.refresh();
            onChanged?.();
          }}
        />
      ) : null}
    </>
  );
}

/** The Add connection dialog over the accounts, with the venues it reads while it is open. */
function AccountsAdd({
  api,
  now,
  adding,
  navigate,
  installs,
  onMade,
}: {
  api: ConnectorVenuesApi;
  now: () => string;
  adding: string;
  navigate: ConnectorsProps["navigate"];
  installs: PluginInstallApi | undefined;
  onMade: () => void;
}) {
  const venues = useResource((signal) => api.venues(signal), { now });
  const rows = useMemo(() => venues.state.data ?? [], [venues.state.data]);
  return (
    <AddConnectionFlow
      title="Add account"
      api={api}
      now={now}
      rows={rows}
      adding={adding}
      onAdding={(venue) => navigate(accountsAddAddress(venue), { replace: true })}
      onMade={onMade}
      onOpenAccount={(key) => navigate(accountAddress(key))}
      onInstall={(venue) => navigate(venue && installs ? `/live/connectors?install=${encodeURIComponent(firstMissing(venue)?.plugin ?? venue.id)}` : venue?.plugin ? "/plugins/marketplace" : "/plugins")}
      onInstalled={venues.refresh}
      installs={installs}
    />
  );
}
