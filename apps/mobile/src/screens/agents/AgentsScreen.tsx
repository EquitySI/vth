import { useEffect, useMemo, useState } from "react";
import { BackHandler } from "react-native";
import type { Transport } from "../../api/transport";
import { useOpenAddress } from "../app-shell/AppShell";
import { agentAddress } from "../app-shell/places";
import { BesideList, useBeside } from "../shared/BesideList";
import { OnComputer } from "../shared/OnComputer";
import { useActive } from "../shared/active";
import { useAppPrefs } from "../shared/appPrefs";
import { AgentPage } from "./AgentPage";
import { Agents } from "./Agents";
import { createAgentsClient } from "./client";

// Agents over the paired computer: the list alone on a phone, and beside the open agent on a tablet. The address says what is
// open: `/agents`, with `?new=1` for New agent, and `/agents/<id>` with `?tab=` for a page of the agent.

export interface AgentsAddress {
  id?: string | undefined;
  tab?: string | undefined;
  new?: string | undefined;
  /** The agent was made a moment ago. */
  created?: string | undefined;
}

export function AgentsScreen({ address }: { address: AgentsAddress }) {
  return <OnComputer place="agents">{(transport) => <AgentsPlace transport={transport} address={address} />}</OnComputer>;
}

const INNER = new Set(["schedules", "skills", "memory", "soul"]);

function AgentsPlace({ transport, address }: { transport: Transport | null; address: AgentsAddress }) {
  const navigate = useOpenAddress();
  const beside = useBeside("tablet");
  // What the person chose to see first of an agent (Settings, Agent view).
  const { prefs } = useAppPrefs();
  // The client of the computer the page was opened on, for as long as the page is there.
  const client = useMemo(() => createAgentsClient(transport), [transport]);
  const [changes, setChanges] = useState(0);
  const { id, tab } = address;
  // Android's own Back does what the button in the header does: from a page of the settings to them, from the agent to the list.
  const inner = INNER.has(tab ?? "");
  const covers = useActive() && id !== undefined && (inner || !beside);
  useEffect(() => {
    if (!covers || id === undefined) {
      return undefined;
    }
    const pressed = BackHandler.addEventListener("hardwareBackPress", () => {
      navigate(inner ? agentAddress(id, "settings") : "/agents");
      return true;
    });
    return () => pressed.remove();
  }, [covers, id, inner, navigate]);

  return (
    <BesideList
      from="tablet"
      list={
        <Agents
          client={client}
          current={id}
          creating={address.new === "1"}
          changes={changes}
          onOpen={(agent) => navigate(agentAddress(agent, prefs.agentView))}
          onNew={() => navigate("/agents?new=1")}
          onCreated={(agent) => {
            // The list stays mounted under the page of the new agent, at the address it has: New agent leaves that first.
            navigate("/agents");
            navigate(`${agentAddress(agent, prefs.agentView)}&created=1`);
          }}
          onClose={() => navigate("/agents")}
        />
      }
      detail={
        id === undefined ? undefined : (
          <AgentPage key={id} client={client} id={id} tab={tab} created={address.created === "1"} beside={beside} navigate={navigate} onBack={() => navigate("/agents")} onChanged={() => setChanges((count) => count + 1)} />
        )
      }
      hint={{ icon: "bot", title: "Choose an agent", text: "Its page opens here, beside the list." }}
    />
  );
}
