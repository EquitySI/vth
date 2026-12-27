import { useEffect, useReducer, useState } from "react";
import { chatListOf } from "../../api/chats";
import { useConnection } from "../../connection/provider";
import type { AgentsView as AgentsData } from "../../design/contract/agents";
import type { Computer } from "../../design/contract/computers";
import { useComputers } from "../app-shell/computers";
import { useEngines } from "../chat/useEngines";
import { useActive } from "../shared/active";
import { nowIso, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { useStillOpen, useTap } from "../shared/tap";
import { AgentsView } from "./AgentsView";
import { NewAgentSheet } from "./NewAgentSheet";
import { Team } from "./Team";
import type { AgentsClient } from "./client";
import { AGENTS_MS, agentsReducer, initialAgentsUi, isFirstRun, type AgentsUi } from "./list";
import { blankAgent, createAgent, fromRole, initialNewAgent, newAgentOf, problemsOf, type NewAgentUi } from "./newAgent";

// The container of the Agents list: the agents with the chats that say what each does, read when the list opens, on return and
// every 15 s while it is in front; New agent over it, and Build your team in its place while there is no team. The search and
// the filters outlive the screen, so Back from an agent returns to the same list.

export interface AgentsProps {
  client: AgentsClient;
  /** The agent that is open beside the list. */
  current?: string | undefined;
  /** New agent is open (`/agents?new=1`). */
  creating: boolean;
  /** Counts what was done to an agent beside the list: the list reads again when it changes. */
  changes?: number | undefined;
  onOpen: (id: string) => void;
  onNew: () => void;
  onCreated: (id: string) => void;
  /** New agent was closed. */
  onClose: () => void;
}

/** The list as it was left, with the computer it is about. */
let left: { computer: string; ui: AgentsUi } | null = null;

const HERE: Pick<Computer, "id" | "name"> = { id: "", name: "" };

export function Agents({ client, current, creating, changes = 0, onOpen, onNew, onCreated, onClose }: AgentsProps) {
  const { state: link } = useConnection();
  const { current: here } = useComputers();
  const active = useActive();
  const every = { now: nowIso, ...(active ? { refreshMs: AGENTS_MS } : {}) };
  const agents = useResource<AgentsData>((signal) => client.agents(signal), every);
  // Without the chats a row still says who the agent is.
  const chats = useResource((signal) => client.sessions(signal), every);
  const refresh = () => {
    agents.refresh();
    chats.refresh();
  };
  useRefreshOnReturn(active, refresh);
  useRefreshOnLink(link === "connected", refresh);
  useEffect(() => {
    if (changes > 0) {
      refresh();
    }
    // Only a change beside the list reads again: a new `refresh` function on each render must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [changes]);

  const [ui, dispatch] = useReducer(agentsReducer, undefined, () => (left?.computer === here ? { ...(left?.ui ?? initialAgentsUi), sheet: false } : initialAgentsUi));
  useEffect(() => {
    left = here ? { computer: here, ui } : null;
  }, [here, ui]);

  const [hiring, setHiring] = useState(false);
  const [blank, setBlank] = useState(false);
  const { data } = agents.state;
  const team =
    hiring || (data !== null && isFirstRun(data)) ? (
      <Team
        client={client}
        onHiring={(open) => {
          setHiring(open);
          if (!open) {
            refresh();
          }
        }}
        onBlank={() => {
          setBlank(true);
          onNew();
        }}
      />
    ) : undefined;
  return (
    <>
      <AgentsView
        state={agents.state}
        chats={chatListOf(chats.state.data ?? [], data, HERE).items}
        ui={ui}
        current={current}
        team={team}
        onUi={dispatch}
        onRetry={() => {
          agents.retry();
          chats.retry();
        }}
        onOpen={onOpen}
        onNew={onNew}
      />
      {creating ? (
        <NewAgentPlace
          client={client}
          start={blank ? blankAgent : initialNewAgent}
          taken={data?.items.map((agent) => agent.name) ?? []}
          onReadAgain={refresh}
          onCreated={onCreated}
          onClose={() => {
            setBlank(false);
            onClose();
          }}
        />
      ) : null}
    </>
  );
}

interface NewAgentPlaceProps {
  client: AgentsClient;
  start: NewAgentUi;
  taken: readonly string[];
  onReadAgain: () => void;
  onCreated: (id: string) => void;
  onClose: () => void;
}

function NewAgentPlace({ client, start, taken, onReadAgain, onCreated, onClose }: NewAgentPlaceProps) {
  const [ui, setUi] = useState(start);
  const roles = useResource((signal) => client.templates(signal), { now: nowIso });
  const engines = useEngines(client, ui.engine?.harness ?? null);
  const tap = useTap(onReadAgain);
  const stillOpen = useStillOpen();
  const put = (part: Partial<NewAgentUi>) => setUi((now) => ({ ...now, ...part }));
  const create = async () => {
    const problems = problemsOf(ui, taken);
    if (problems.name !== null || problems.description !== null) {
      put({ tried: true });
      return;
    }
    put({ creating: true, failure: null });
    const outcome = await createAgent(tap, client, newAgentOf(ui));
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      onReadAgain();
      if (stillOpen()) {
        // The list stays mounted under the page of the new agent: its sheet ends here.
        onClose();
        onCreated(outcome.value.id);
      }
      return;
    }
    put({ creating: false, tried: true, failure: { open: outcome.is === "open", text: outcome.text } });
  };
  return (
    <NewAgentSheet
      ui={ui}
      roles={roles.state}
      engines={engines}
      taken={taken}
      onUi={put}
      onRole={(role) => setUi(role ? fromRole(role) : blankAgent)}
      onCreate={create}
      onRetryRoles={roles.retry}
      onClose={onClose}
    />
  );
}
