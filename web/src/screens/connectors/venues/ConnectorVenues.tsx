import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { PluginInstalls, type PluginInstallApi } from "../../shared/PluginInstalls";
import { toErrorView, useResource } from "../../shared/resource";
import { draftName, modeFor, type ConnectorVenue, type ConnectorVenuesApi } from "./api";
import { AddConnectionDialog } from "./AddConnectionDialog";
import { addReducer, defaultName, modesOf, requestOf, startAdd, validateAdd } from "./addConnection";
import type { ConnectorsPart } from "./ConnectorsSwitch";
import { ConnectorVenuesView } from "./ConnectorVenuesView";
import { initialVenuesUi, type VenuesUi } from "./venues";

// The container of /live/connectors (the venues): loads them and runs the Add connection flow. The address holds the venue
// that is being added (`?add=<venue>`; `?add=` with none chosen yet). It gets the API and the clock as props.
//
// A Test makes a draft account under a generated name and removes it before it answers; a draft still on its way when the
// dialog closes or the page goes is removed as soon as the test ends, and on unload where the browser lets it.

export interface ConnectorVenuesProps {
  api: ConnectorVenuesApi;
  now: () => string;
  /** The venue the address asks to add a connection to: "" for none chosen yet, null for no dialog. */
  adding: string | null;
  onPart: (part: ConnectorsPart) => void;
  /** Go to an address: the dialog's venue, the account that was made, the plugin manager. */
  navigate: (address: string, options?: { replace?: boolean }) => void;
  /** The connector plugins of the catalog, installed in place (UX11-19): under the table, and in the dialog while its
   * venue is not installed. */
  installs?: PluginInstallApi | undefined;
  /** The venue the address asks to install (`?install=<venue>`): its connector's install starts once. */
  installing?: string | null | undefined;
}

export const addAddress = (venue: string | null): string => (venue === null ? "/live/connectors" : `/live/connectors?add=${encodeURIComponent(venue)}`);

/** `/live/connectors?install=<venue>`: install the connector of a venue in place. */
export const installAddress = (venue: string): string => `/live/connectors?install=${encodeURIComponent(venue)}`;

export function ConnectorVenues({ api, now, adding, onPart, navigate, installs, installing = null }: ConnectorVenuesProps) {
  const venues = useResource((signal) => api.venues(signal), { now, isEmpty: (rows) => rows.length === 0 });
  const names = useResource((signal) => api.taken(signal), { now });
  const [ui, setUi] = useState<VenuesUi>(initialVenuesUi);
  const rows = useMemo(() => venues.state.data ?? [], [venues.state.data]);
  const [add, dispatch] = useReducer(addReducer, startAdd("", ""));
  const venue = rows.find((row) => row.id === add.venue);
  /** The connections made here since the page opened: their names are taken too. */
  const [made, setMade] = useState<string[]>([]);
  const taken = useMemo(() => [...(names.state.data ?? []), ...made], [names.state.data, made]);
  /** The draft of a test on its way: removed on unload if the page goes first. */
  const testing = useRef<string | null>(null);
  /** Counts the times the dialog closed: a test that answers after its dialog closed shows nothing but a draft left. */
  const closed = useRef(0);

  useEffect(() => {
    const gone = () => {
      if (testing.current) {
        void api.remove(testing.current).catch(() => undefined);
      }
    };
    window.addEventListener("pagehide", gone);
    return () => window.removeEventListener("pagehide", gone);
  }, [api]);

  /** The dialog starts again when the address names another venue, and when it is closed. */
  const open = adding !== null;
  useEffect(() => {
    const found = adding === null || adding === "" ? undefined : rows.find((row) => row.id === adding);
    if (adding !== null && adding !== "" && !found) {
      return;
    }
    if ((found?.id ?? "") !== add.venue || adding === null) {
      const mode = modesOf(found)[0] ?? "test";
      const connector = modeFor(found, mode)?.connector ?? "";
      dispatch({ type: "venue", venue: found?.id ?? "", name: found ? defaultName(connector, taken) : "", mode });
    }
  }, [adding, rows, taken, add.venue]);

  const check = (): ReturnType<typeof requestOf> => {
    const problems = validateAdd(add, venue, taken);
    if (problems.length > 0 || !venue) {
      dispatch({ type: "invalid", problems });
      return null;
    }
    return requestOf(add, venue);
  };

  const test = () => {
    const request = check();
    if (!request) {
      return;
    }
    const draft = draftName(taken, request.connector);
    testing.current = `${request.connector}:${draft}`;
    const epoch = closed.current;
    dispatch({ type: "testing" });
    return api.test(request, draft).then(
      (result) => {
        testing.current = null;
        dispatch(epoch === closed.current ? { type: "tested", result } : { type: "lateTest", result });
      },
      (error: unknown) => {
        testing.current = null;
        if (epoch === closed.current) {
          dispatch({ type: "testFailed", error: toErrorView(error) });
        }
      },
    );
  };

  const counted = (key: string) => {
    setMade((list) => [...list, key]);
    venues.patch((list) => list.map((row) => (row.id === add.venue ? { ...row, accounts: row.accounts + 1, readiness: row.readiness === "needs_setup" ? "ready" : row.readiness } : row)));
  };

  const save = () => {
    const request = check();
    if (!request) {
      return;
    }
    dispatch({ type: "saving" });
    return api.save(request).then(
      (outcome) => {
        if (outcome.kind === "challenge") {
          counted(outcome.key);
          dispatch({ type: "asked", challenge: outcome.challenge, key: outcome.key });
          return;
        }
        counted(outcome.account.key);
        dispatch({ type: "saved", account: outcome.account, refused: outcome.refused });
      },
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  const verify = () => {
    if (!add.code || !add.key) {
      return;
    }
    const { key, code } = add;
    dispatch({ type: "code", action: { type: "verifying" } });
    return api.verify(key, code).then(
      (outcome) =>
        outcome.kind === "connected"
          ? dispatch({ type: "verified", account: outcome.account })
          : dispatch({ type: "code", action: { type: "sent", challenge: outcome.challenge } }),
      (error: unknown) => dispatch({ type: "code", action: { type: "refused", error: toErrorView(error) } }),
    );
  };

  const resend = () => {
    if (!add.code || !add.key) {
      return;
    }
    const { key, code } = add;
    dispatch({ type: "code", action: { type: "resending" } });
    return api.resend(key, code).then(
      (challenge) => dispatch({ type: "code", action: { type: "sent", challenge } }),
      (error: unknown) => dispatch({ type: "code", action: { type: "refused", error: toErrorView(error) } }),
    );
  };

  const removeDraft = (draft: string) =>
    api.remove(draft).then(
      () => dispatch({ type: "removed", draft }),
      () => undefined,
    );

  const install = (target: ConnectorVenue | null) => {
    if (installs && target) {
      navigate(installAddress(target.id));
      return;
    }
    navigate(target?.plugin ? "/plugins/marketplace" : "/plugins");
  };
  const installed = () => {
    venues.refresh();
  };

  return (
    <ConnectorVenuesView
      venues={venues.state}
      ui={ui}
      onUi={setUi}
      onPart={onPart}
      onRetry={venues.retry}
      onAdd={(id) => navigate(addAddress(id ?? ""))}
      onInstall={install}
      plugins={
        installs ? (
          <PluginInstalls
            api={installs}
            kind="connector"
            now={now}
            title="Connector plugins"
            subtitle="Every connector plugin of the catalog: installed first, then the ones to install. A venue is listed above once its plugin is installed."
            doneNote={(item) => `${item.title} is listed with the venues.`}
            start={installing}
            onStarted={() => navigate(addAddress(null), { replace: true })}
            onInstalled={installed}
          />
        ) : undefined
      }
      dialog={
        open ? (
          <AddConnectionDialog
            add={add}
            venues={rows}
            onVenue={(id) => navigate(addAddress(id), { replace: true })}
            onName={(value) => dispatch({ type: "name", value })}
            onMode={(value) => {
              dispatch({ type: "mode", value });
              const connector = modeFor(venue, value)?.connector;
              if (connector) {
                dispatch({ type: "name", value: defaultName(connector, taken) });
              }
            }}
            onValue={(field, value) => dispatch({ type: "value", field, value })}
            onTest={test}
            onSave={save}
            onWay={(way) => dispatch({ type: "code", action: { type: "way", way } })}
            onCode={(value) => dispatch({ type: "code", action: { type: "code", value } })}
            onResend={resend}
            onVerify={verify}
            onRemoveDraft={removeDraft}
            onInstall={install}
            installs={
              installs ? (
                <PluginInstalls
                  api={installs}
                  kind="connector"
                  now={now}
                  title="Connectors to install"
                  subtitle="A venue is offered in Venue once its connector is installed."
                  only={(item) => (item.adds ?? null) !== null && (!item.installed || item.restart_pending === true)}
                  doneNote={(item) => `${item.title} can be chosen in Venue now.`}
                  onInstalled={installed}
                />
              ) : undefined
            }
            onOpenAccount={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key).replaceAll("%3A", ":")}`)}
            onClose={() => {
              closed.current += 1;
              dispatch({ type: "close" });
              navigate(addAddress(null), { replace: true });
            }}
          />
        ) : null
      }
    />
  );
}
