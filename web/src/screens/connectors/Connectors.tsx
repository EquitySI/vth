import { useEffect, useReducer, useState } from "react";
import type { SignInApi } from "../../api/connectors";
import type { ConnectorsApi } from "../../design/contract/connectors";
import { toErrorView, useResource } from "../shared/resource";
import { ConnectorsView } from "./ConnectorsView";
import { SignInDialog } from "./SignInDialog";
import { connectorOf, connectorsReducer, initialConnectorsUi, requestOf, validateAdd, type StatusChange } from "./screen";

// The container of S-18: loads the two commands the account center is built from, applies the status
// changes the PC reports while the page is open, and runs the Add account flow. It gets the API and the
// clock as props, so it never imports a mock.

export interface ConnectorsProps {
  api: ConnectorsApi;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The account open beside the list (tablet). */
  selected?: string | undefined;
  compact?: boolean | undefined;
  /** The card that starts open. */
  initialOpen?: string | undefined;
  /** The sign-in calls; an account just added that needs one opens its dialog. Left out, none opens. */
  signIn?: SignInApi | undefined;
}

export function accountAddress(key: string): string {
  return `/live/accounts?account=${encodeURIComponent(key).replaceAll("%3A", ":")}`;
}

export function Connectors({ api, now, navigate, selected, compact, initialOpen, signIn }: ConnectorsProps) {
  const list = useResource((signal) => api.list(signal), { now });
  const accounts = useResource((signal) => api.accounts(signal), { now, isEmpty: (rows) => rows.length === 0 });
  const { patch } = accounts;
  const [ui, dispatch] = useReducer(connectorsReducer, { ...initialConnectorsUi, open: initialOpen ?? null });
  const [changes, setChanges] = useState<StatusChange[]>([]);
  const [signingIn, setSigningIn] = useState<string | null>(null);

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

  const connectors = list.state.data?.connectors ?? [];
  const venues = list.state.data?.venues ?? [];

  /** The fields of a connector are read when it is chosen; an answer for a connector left since is dropped by the reducer. */
  const loadForm = (connector: string) => {
    if (connector === "") {
      return;
    }
    api.form(connector).then(
      (form) => dispatch({ type: "formLoaded", connector, form }),
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  const submit = () => {
    if (!ui.add) {
      return;
    }
    const problems = validateAdd(ui.add, connectors);
    if (problems.length > 0) {
      dispatch({ type: "invalid", problems });
      return;
    }
    dispatch({ type: "sending" });
    api.addAccount(requestOf(ui.add)).then(
      (account) => {
        patch((rows) => [...rows, account]);
        dispatch({ type: "added" });
        if (signIn && account.status === "needs_auth") {
          setSigningIn(account.key);
        }
      },
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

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
      onAdd={(venue) => {
        const connector = connectorOf(connectors, venues, venue);
        dispatch({ type: "openAdd", connector, venue: venue ?? connectors.find((item) => item.id === connector)?.venue ?? "" });
        loadForm(connector);
      }}
      onVenue={(venue) => {
        const connector = connectorOf(connectors, venues, venue);
        dispatch({ type: "select", connector, venue });
        loadForm(connector);
      }}
      onSelect={(connector) => {
        dispatch({ type: "select", connector, venue: connectors.find((item) => item.id === connector)?.venue ?? "" });
        loadForm(connector);
      }}
      onAccount={(value) => dispatch({ type: "account", value })}
      onValue={(name, value) => dispatch({ type: "value", name, value })}
      onSubmitAdd={submit}
      onCloseAdd={() => dispatch({ type: "closeAdd" })}
      dialog={
        signIn && signingIn ? (
          <SignInDialog api={signIn} accountKey={signingIn} onSignedIn={() => accounts.refresh()} onClose={() => setSigningIn(null)} />
        ) : null
      }
    />
  );
}
