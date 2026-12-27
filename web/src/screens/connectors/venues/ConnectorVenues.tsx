import { useMemo, useState } from "react";
import { PluginInstalls, type PluginInstallApi } from "../../shared/PluginInstalls";
import { useResource } from "../../shared/resource";
import type { ConnectorVenue, ConnectorVenuesApi } from "./api";
import { AddConnectionFlow } from "./AddConnectionFlow";
import type { ConnectorsPart } from "./ConnectorsSwitch";
import { ConnectorVenuesView } from "./ConnectorVenuesView";
import { firstMissing, initialVenuesUi, type VenuesUi } from "./venues";

// The container of /live/connectors (the venues): loads them and runs the Add connection flow. The address holds the venue
// that is being added (`?add=<venue>`; `?add=` with none chosen yet). It gets the API and the clock as props.
// The flow itself is AddConnectionFlow, which the accounts page opens too.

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
  /** The plugin, or the venue, the address asks to install (`?install=<id>`): its connector's install starts once. */
  installing?: string | null | undefined;
}

export const addAddress = (venue: string | null): string => (venue === null ? "/live/connectors" : `/live/connectors?add=${encodeURIComponent(venue)}`);

/** `/live/connectors?install=<plugin or venue>`: install a connector in place. */
export const installAddress = (wanted: string): string => `/live/connectors?install=${encodeURIComponent(wanted)}`;

export function ConnectorVenues({ api, now, adding, onPart, navigate, installs, installing = null }: ConnectorVenuesProps) {
  const venues = useResource((signal) => api.venues(signal), { now, isEmpty: (rows) => rows.length === 0 });
  const [ui, setUi] = useState<VenuesUi>(initialVenuesUi);
  const rows = useMemo(() => venues.state.data ?? [], [venues.state.data]);

  const install = (target: ConnectorVenue | null, plugin: string | null = null) => {
    if (installs && target) {
      navigate(installAddress(plugin ?? firstMissing(target)?.plugin ?? target.id));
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
        <AddConnectionFlow
          api={api}
          now={now}
          rows={rows}
          adding={adding}
          onAdding={(id) => navigate(addAddress(id), { replace: true })}
          onMade={(_key, id) =>
            venues.patch((list) =>
              list.map((row) => (row.id === id ? { ...row, accounts: row.accounts + 1, readiness: row.readiness === "needs_setup" ? "ready" : row.readiness } : row)),
            )
          }
          onOpenAccount={(key) => navigate(`/live/accounts?account=${encodeURIComponent(key).replaceAll("%3A", ":")}`)}
          onInstall={install}
          onInstalled={installed}
          installs={installs}
        />
      }
    />
  );
}
