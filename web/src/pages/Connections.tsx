import { useNavigate, useSearchParams } from "react-router-dom";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { connectionsApi } from "../screens/connections/api";
import { Connections as ConnectionsScreen } from "../screens/connections/Connections";
import { copyText } from "../screens/connections/copyText";
import { connectionsTabOf } from "../screens/connections/connections";
import { connectorVenuesApi } from "../screens/connectors/venues/api";
import { ConnectorVenues } from "../screens/connectors/venues/ConnectorVenues";
import { ConnectorsSwitch, connectorsAddress, connectorsPartOf, type ConnectorsPart } from "../screens/connectors/venues/ConnectorsSwitch";
import { pluginInstallApi } from "../screens/shared/PluginInstalls";

const now = () => new Date().toISOString();

/** The export keys, acting over MCP and the acting log (S-28, Spec 16 section 18.27, Spec 38): `?view=export`. A new key
 * lives only in the state of its one dialog and is gone when the dialog closes. The open tab is in the address. */
function ExportAccess({ onPart }: { onPart: (part: ConnectorsPart) => void }) {
  const [address, set] = useAddressState({ view: "export", tab: "keys" });
  const tab = connectionsTabOf(new URLSearchParams({ tab: address.tab }));
  return (
    <ConnectionsScreen
      api={connectionsApi}
      now={now}
      copy={copyText}
      tab={tab}
      navigate={(to) => set({ tab: connectionsTabOf(new URLSearchParams(to.split("?")[1] ?? "")) })}
      switcher={<ConnectorsSwitch part="export" onPart={onPart} />}
    />
  );
}

/** Connectors (`/live/connectors`): the venues with Add connection (`?add=<venue>`), and the export access
 * (`?view=export`). */
export function Connections() {
  const navigate = useNavigate();
  const [query] = useSearchParams();
  const part = connectorsPartOf(query);
  const onPart = (next: ConnectorsPart) => navigate(connectorsAddress(next));
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      {part === "export" ? (
        <ExportAccess onPart={onPart} />
      ) : (
        <ConnectorVenues
          api={connectorVenuesApi}
          now={now}
          adding={query.get("add")}
          onPart={onPart}
          navigate={(to, options) => navigate(to, options)}
          installs={pluginInstallApi}
          installing={query.get("install")}
        />
      )}
    </>
  );
}
