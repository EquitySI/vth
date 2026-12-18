import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { connectionsApi } from "../screens/connections/api";
import { Connections as ConnectionsScreen } from "../screens/connections/Connections";
import { copyText } from "../screens/connections/copyText";
import { connectionsTabOf } from "../screens/connections/connections";

const now = () => new Date().toISOString();

/** Connections (S-28, Spec 16 section 18.27, Spec 38, `/live/connectors?view=export`): the export keys, acting over MCP and the acting
 * log. A new key lives only in the state of its one dialog and is gone when the dialog closes. The open tab is in the
 * address (`?tab=acting`, section 13.2). */
export function Connections() {
  const [address, set] = useAddressState({ tab: "keys" });
  const tab = connectionsTabOf(new URLSearchParams({ tab: address.tab }));
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <ConnectionsScreen
        api={connectionsApi}
        now={now}
        copy={copyText}
        tab={tab}
        navigate={(to) => set({ tab: connectionsTabOf(new URLSearchParams(to.split("?")[1] ?? "")) })}
      />
    </>
  );
}
