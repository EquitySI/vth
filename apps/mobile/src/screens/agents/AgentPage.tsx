import { useState } from "react";
import { useConnection } from "../../connection/provider";
import { own } from "../../design/i18n";
import { useComputers } from "../app-shell/computers";
import { agentAddress, scheduleAddress } from "../app-shell/places";
import type { EngineChoice } from "../chat/modelSheet";
import { useEngines } from "../chat/useEngines";
import { useActive } from "../shared/active";
import { useAppPrefs } from "../shared/appPrefs";
import { useFlips } from "../shared/flips";
import { nowIso, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { useOpened, useResource } from "../shared/resource";
import { failureOf, useStillOpen, useTap, type Outcome } from "../shared/tap";
import { AgentPageView, initialAgentUi, type AgentUi } from "./AgentPageView";
import { skillKey } from "./AgentSkillsView";
import { initialSoulUi, type SoulUi } from "./AgentSoulView";
import type { AgentEdit, AgentsClient } from "./client";
import { AGENTS_MS } from "./list";
import { changedAgent, homeOf, isLocked, isWorking, placeOf } from "./page";
import { overwriteSoul, saveSoul, type SoulSaved } from "./soul";

// The container of an agent's page. It reads the agent when the page opens, on return and every 15 s while it is in front.
// Every change is one tap: a switch stands at its new side at once and goes back when the computer refuses, and after a lost
// answer the page is read again and says that the change is not confirmed.

export interface AgentPageProps {
  client: AgentsClient;
  id: string;
  /** What the address opens (`?tab=`). */
  tab?: string | undefined;
  created: boolean;
  beside: boolean;
  navigate: (address: string) => void;
  onBack: () => void;
  /** Something the list beside the page shows was changed. */
  onChanged: () => void;
}

const ACTIVE = "active";

export function AgentPage({ client, id, tab, created, beside, navigate, onBack, onChanged }: AgentPageProps) {
  const { state: link } = useConnection();
  const { state: computers, current } = useComputers();
  const { prefs } = useAppPrefs();
  const inFront = useActive();
  const place = placeOf(tab, prefs.agentView);
  const at = computers.data?.find((row) => row.id === current);
  const computer = at ? own(at.name) : "the computer";

  const page = useResource((signal) => client.page(id, signal), { now: nowIso, ...(inFront ? { refreshMs: AGENTS_MS } : {}) });
  const [ui, setUi] = useState<AgentUi>(initialAgentUi);
  const [soulUi, setSoulUi] = useState<SoulUi>(initialSoulUi);
  const [query, setQuery] = useState("");
  const [file, setFile] = useState<string | null>(null);
  const [skill, setSkill] = useState<string | null>(null);
  const [engine, setEngine] = useState<EngineChoice | null>(null);
  const [running, setRunning] = useState<readonly string[]>([]);

  // The row of Settings counts what the page of the skills lists.
  const readsSkills = place === "skills" || place === "settings";
  const skills = useOpened(readsSkills ? id : null, client.skills, nowIso);
  const skillText = useOpened(skill, (name, signal) => client.skill(id, name, signal), nowIso);
  const memory = useOpened(place === "memory" ? id : null, client.memory, nowIso);
  const note = useOpened(file, (name, signal) => client.memoryFile(id, name, signal), nowIso);
  // A soul that is being edited stays the version that was read, also while another page of the agent is open.
  const soul = useOpened(place === "soul" || soulUi.draft !== null ? id : null, client.soul, nowIso);

  const refresh = () => {
    page.refresh();
    if (readsSkills) {
      skills.refresh();
    }
  };
  useRefreshOnReturn(inFront, refresh);
  useRefreshOnLink(link === "connected", refresh);
  const tap = useTap(refresh);
  const stillOpen = useStillOpen();
  const { flips, flip } = useFlips(tap);

  const put = (part: Partial<AgentUi>) => setUi((now) => ({ ...now, ...part }));
  const failed = (outcome: Outcome<unknown> | null) => {
    if (outcome && outcome.is !== "done") {
      put({ failure: { open: outcome.is === "open", text: outcome.text } });
    }
  };
  const agent = page.state.data?.agent;
  const shown = agent && engine ? { ...page.state, data: { ...page.state.data!, agent: { ...agent, harness: { name: engine.harness, model: engine.model }, reasoning: engine.level } } } : page.state;
  const engines = useEngines(client, shown.data?.agent.harness.name ?? null);

  const active = async (on: boolean) => {
    put({ failure: null });
    failed(
      await flip(ACTIVE, on, (tapId) => client.turn(id, on, tapId), (next) => {
        page.patch((data) => ({ ...data, agent: changedAgent(data.agent, next) }));
        onChanged();
      }),
    );
  };
  const answerWith = async (next: EngineChoice) => {
    const same = agent && agent.harness.name === next.harness && agent.harness.model === next.model && agent.reasoning === next.level;
    // The second tap of a double tap is on the choice that the first one made.
    if (engine !== null || same) {
      return;
    }
    setEngine(next);
    put({ failure: null });
    const outcome = await tap("engine", (tapId) => client.edit(id, { engine: next }, tapId));
    if (outcome?.is === "done") {
      const saved = outcome.value;
      page.patch((data) => ({ ...data, agent: changedAgent(data.agent, saved) }));
    }
    setEngine(null);
    failed(outcome);
  };
  const saveEdit = async () => {
    const form = ui.edit;
    if (!form || !agent) {
      return;
    }
    const name = form.name.trim();
    const description = form.description.trim();
    const changes: AgentEdit = { ...(name === agent.name ? {} : { name }), ...(description === agent.description ? {} : { description }) };
    if (Object.keys(changes).length === 0) {
      put({ edit: null });
      return;
    }
    put({ edit: { ...form, saving: true, failure: null } });
    const outcome = await tap("edit", (tapId) => client.edit(id, changes, tapId));
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      page.patch((data) => ({ ...data, agent: changedAgent(data.agent, outcome.value) }));
      put({ edit: null });
      onChanged();
      return;
    }
    put({ edit: { ...form, saving: false, failure: outcome.text } });
  };
  const remove = async () => {
    if (!page.state.data || isWorking(page.state.data)) {
      put({ remove: { sending: false, failure: "It works now. Wait until it is done." } });
      return;
    }
    put({ remove: { sending: true, failure: null } });
    const outcome = await tap("delete", async (tapId) => {
      try {
        await client.remove(id, tapId);
      } catch (error) {
        // After a lost answer the agent is looked for: one that is gone was deleted.
        const roster = failureOf(error).is === "open" ? await client.roster().catch(() => null) : null;
        if (roster === null || roster.some((bot) => bot.id === id)) {
          throw error;
        }
      }
    });
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      onChanged();
      if (stillOpen()) {
        // The page stays mounted under the list: its question closes first.
        put({ remove: null });
        navigate("/agents");
      }
      return;
    }
    put({ remove: { sending: false, failure: outcome.text } });
  };
  const askRenew = () => {
    const home = page.state.data ? homeOf(page.state.data) : null;
    if (home !== null && agent) {
      put({ renew: { kind: "renew", home, agent: { id, name: agent.name }, unconfirmed: false, sending: false, refusal: null }, done: null });
    }
  };
  const renew = async () => {
    const form = ui.renew;
    if (!form) {
      return;
    }
    put({ renew: { ...form, sending: true, refusal: null, unconfirmed: false } });
    const outcome = await tap("renew", (tapId) => client.renewHome(id, form.home, tapId));
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      put({ renew: null, done: "Home was renewed" });
      page.refresh();
      return;
    }
    put({ renew: { ...form, sending: false, refusal: outcome.text, unconfirmed: outcome.is === "open" } });
  };
  const runNow = async (schedule: string) => {
    if (running.includes(schedule)) {
      return;
    }
    setRunning((now) => [...now, schedule]);
    put({ failure: null });
    const outcome = await tap(`run ${schedule}`, (tapId) => client.runNow(id, schedule, tapId));
    setRunning((now) => now.filter((one) => one !== schedule));
    failed(outcome);
    if (outcome?.is === "done") {
      page.refresh();
    }
  };
  /** The field stays open while it saves, so what is typed meanwhile is an edit of the soul that was saved. */
  const write = async (send: (text: string) => Promise<SoulSaved | null>) => {
    const text = soulUi.draft;
    if (text === null) {
      return;
    }
    setSoulUi((now) => ({ ...now, saving: true, saved: false, changed: false, problem: null }));
    const end = await send(text);
    if (end === null) {
      return;
    }
    if (end.is === "saved") {
      soul.patch(() => end.soul);
      setSoulUi((now) => (now.draft === text ? { ...initialSoulUi, saved: true } : { ...initialSoulUi, draft: now.draft }));
      return;
    }
    setSoulUi((now) => ({ ...now, saving: false, changed: end.is === "changed", problem: end.is === "failed" ? end.text : null }));
  };
  const read = soul.state.data;

  return (
    <AgentPageView
      state={shown}
      place={place}
      ui={ui}
      engines={engines}
      computer={computer}
      active={flips[ACTIVE] ?? null}
      created={created}
      running={running}
      beside={beside}
      handlers={{
        onBack,
        onRetry: page.retry,
        onPlace: (next) => {
          if (soulUi.draft === null) {
            setSoulUi(initialSoulUi);
          }
          setFile(null);
          setSkill(null);
          navigate(agentAddress(id, next));
        },
        onNewChat: () => navigate(`/chat?new=1&agent=${encodeURIComponent(id)}`),
        onOpenChat: (session) => navigate(`/chat?session=${encodeURIComponent(session)}`),
        onComputers: () => navigate("/computers"),
        onActive: active,
        onUi: put,
        onEngine: answerWith,
        onSaveEdit: saveEdit,
        onDelete: remove,
        onAskRenew: askRenew,
        onRenew: renew,
        onRunNow: runNow,
        onOpenSchedule: (schedule) => navigate(scheduleAddress(id, schedule)),
        onAllSchedules: () => navigate("/agents/schedules"),
        onNewSchedule: () => navigate(`/agents/schedules?add=1&agent=${encodeURIComponent(id)}`),
      }}
      skills={{
        state: skills.state,
        query,
        flips,
        open: skill,
        text: skillText.state,
        onQuery: setQuery,
        onRetry: skills.retry,
        onOpen: setSkill,
        onRetryText: skillText.retry,
        onSwitch: async (one, on) => {
          const key = skillKey(one);
          put({ failure: null });
          failed(
            await flip(key, on, (tapId) => client.setSkill(id, one.name, on, tapId), () =>
              skills.patch((items) => items.map((item) => (skillKey(item) === key ? { ...item, enabled: on } : item))),
            ),
          );
        },
      }}
      memory={{ state: memory.state, file, text: note.state, onRetry: memory.retry, onFile: setFile, onRetryFile: note.retry }}
      soul={{
        state: soul.state,
        ui: soulUi,
        locked: agent !== undefined && isLocked(agent),
        onRetry: soul.retry,
        onDraft: (draft) => setSoulUi((now) => ({ ...now, draft, saved: false, problem: null })),
        onDiscard: () => setSoulUi(initialSoulUi),
        onReload: () => {
          setSoulUi(initialSoulUi);
          soul.retry();
        },
        onOverwrite: () => write((text) => overwriteSoul(tap, client, id, text)),
        onSave: () => write((text) => (read ? saveSoul(tap, client, id, text, read.sha256) : Promise.resolve(null))),
      }}
    />
  );
}
