import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { PluginInstalls, type PluginInstallApi } from "../../shared/PluginInstalls";
import { toErrorView, useResource } from "../../shared/resource";
import { modeFor, type ConnectorVenue, type ConnectorVenuesApi } from "./api";
import { AddConnectionDialog } from "./AddConnectionDialog";
import { addReducer, defaultName, modesOf, requestOf, startAdd, validateAdd } from "./addConnection";

// The Add connection flow, as the venues page and the accounts page open it: the venue, the form its connector declares,
// Test (`connectors test`: signs in once and keeps nothing), Save (`connectors add --verify`: kept only once the venue
// accepted it) and the code the venue asks for, with Resend. The address holds the venue being added (`?add=<venue>`,
// `?add=` with none chosen yet); the values typed live only here, in memory, while the dialog is open.

export interface AddConnectionFlowProps {
  api: ConnectorVenuesApi;
  now: () => string;
  /** The venues to choose from, as the page read them. */
  rows: readonly ConnectorVenue[];
  /** The venue the address asks for: "" for none chosen yet, null for no dialog. */
  adding: string | null;
  /** Choose another venue (the address changes in place), or close the dialog (null). */
  onAdding: (venue: string | null) => void;
  /** A connection was made on a venue: the page counts it. */
  onMade: (key: string, venue: string) => void;
  onOpenAccount: (key: string) => void;
  /** Install a venue's connector: in place, or on the plugins page. */
  onInstall: (venue: ConnectorVenue | null) => void;
  /** A connector was installed in place: the page reads its venues again. */
  onInstalled: () => void;
  installs?: PluginInstallApi | undefined;
}

export function AddConnectionFlow({ api, now, rows, adding, onAdding, onMade, onOpenAccount, onInstall, onInstalled, installs }: AddConnectionFlowProps) {
  const names = useResource((signal) => api.taken(signal), { now });
  const [add, dispatch] = useReducer(addReducer, startAdd("", ""));
  const venue = rows.find((row) => row.id === add.venue);
  /** The connections made here since the page opened: their names are taken too. */
  const [made, setMade] = useState<string[]>([]);
  const taken = useMemo(() => [...(names.state.data ?? []), ...made], [names.state.data, made]);
  /** Counts the times the dialog closed: a test that answers after its dialog closed shows nothing. */
  const closed = useRef(0);

  /** The names in use are read first: the default name is one no account has. */
  const namesRead = names.state.status !== "loading";

  /** The dialog starts again when the address names another venue, and when it is closed. */
  useEffect(() => {
    if (!namesRead) {
      return;
    }
    const found = adding === null || adding === "" ? undefined : rows.find((row) => row.id === adding);
    if (adding !== null && adding !== "" && !found) {
      return;
    }
    if ((found?.id ?? "") !== add.venue || adding === null) {
      const mode = modesOf(found)[0] ?? "test";
      const connector = modeFor(found, mode)?.connector ?? "";
      dispatch({ type: "venue", venue: found?.id ?? "", name: found ? defaultName(connector, taken) : "", mode });
    }
  }, [adding, rows, taken, add.venue, namesRead]);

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
    const epoch = closed.current;
    dispatch({ type: "testing" });
    return api.test(request).then(
      (result) => {
        if (epoch === closed.current) {
          dispatch({ type: "tested", result });
        }
      },
      (error: unknown) => {
        if (epoch === closed.current) {
          dispatch({ type: "testFailed", error: toErrorView(error) });
        }
      },
    );
  };

  const counted = (key: string) => {
    setMade((list) => [...list, key]);
    onMade(key, add.venue);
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
        dispatch({ type: "saved", account: outcome.account });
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

  if (adding === null) {
    return null;
  }
  return (
    <AddConnectionDialog
      add={add}
      venues={rows}
      onVenue={(id) => onAdding(id)}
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
      onInstall={onInstall}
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
            onInstalled={onInstalled}
          />
        ) : undefined
      }
      onOpenAccount={onOpenAccount}
      onClose={() => {
        closed.current += 1;
        dispatch({ type: "close" });
        onAdding(null);
      }}
    />
  );
}
