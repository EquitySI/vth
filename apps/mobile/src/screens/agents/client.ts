import { argv } from "../../api/argv";
import { change, flagValue, read, runScheduleNow } from "../../api/bots";
import { agentOf, createChatsApi, type ChatsApi } from "../../api/chats";
import type { Transport } from "../../api/transport";
import type {
  AgentEventInfo,
  ActivityListResult,
  BotInfo,
  BotSkillInfo,
  BotSkillText,
  BotSkillsList,
  BotSoul,
  BotTemplateInfo,
  BotsList,
  ChatSession,
  DepartmentsList,
  MemoryFile,
  MemoryList,
  SchedulesList,
} from "../../api/types";
import type { AgentRow } from "../../design/contract/agents";
import { ApiError } from "../../design/contract/common";
import { UPDATE_COMPUTER } from "../chat/client";
import { unpaired } from "../shared/refresh";
import type { AgentNeed, AgentPageData } from "./page";

// What the Agents pages ask one computer and what they change there (Spec 30 section 4.1, Spec 16 sections 18.21 and 18.22).
// A change takes the id of the tap that asked for it and goes out once.

/** What New agent sends; what is null is left to the computer. */
export interface NewAgent {
  name: string;
  description: string;
  template: string | null;
  harness: string | null;
  model: string | null;
  level: string | null;
}

/** An agent as the hiring of a team looks for it. */
export interface Hired {
  id: string;
  name: string;
  template: string | null;
}

export interface AgentEdit {
  name?: string;
  description?: string;
  /** What it answers with; a null model or level goes back to the harness's own. */
  engine?: { harness: string; model: string | null; level: string | null };
}

export interface AgentsClient extends Pick<ChatsApi, "sessions" | "agents" | "harnesses" | "models"> {
  page(id: string, signal?: AbortSignal): Promise<AgentPageData>;
  memory(id: string, signal?: AbortSignal): Promise<MemoryList>;
  memoryFile(id: string, file: string, signal?: AbortSignal): Promise<MemoryFile>;
  skills(id: string, signal?: AbortSignal): Promise<BotSkillInfo[]>;
  skill(id: string, name: string, signal?: AbortSignal): Promise<BotSkillText>;
  soul(id: string, signal?: AbortSignal): Promise<BotSoul>;
  templates(signal?: AbortSignal): Promise<BotTemplateInfo[]>;
  roster(signal?: AbortSignal): Promise<Hired[]>;

  create(agent: NewAgent, tap: string): Promise<AgentRow>;
  hire(template: string, tap: string): Promise<Hired>;
  edit(id: string, changes: AgentEdit, tap: string): Promise<AgentRow>;
  turn(id: string, on: boolean, tap: string): Promise<AgentRow>;
  /** To the trash of the computer. */
  remove(id: string, tap: string): Promise<void>;
  /** A new Home, if `home` is still the one it has. */
  renewHome(id: string, home: string, tap: string): Promise<void>;
  setSkill(id: string, skill: string, on: boolean, tap: string): Promise<void>;
  /** Writes the soul over the version with the digest `sha256`; BOT_CONFLICT when another one is there. */
  saveSoul(id: string, text: string, sha256: string, tap: string): Promise<BotSoul>;
  /** Runs a schedule of the agent now; resolves when the run has ended. */
  runNow(id: string, schedule: string, tap: string): Promise<void>;
}

/** A read that an older vth does not know: it says how to get it. */
async function readNew<T>(transport: Transport, args: string[], signal: AbortSignal | undefined): Promise<T> {
  try {
    return await read<T>(transport, args, signal);
  } catch (error) {
    throw error instanceof ApiError && error.view.code === "FORBIDDEN_COMMAND" ? new ApiError({ ...error.view, message: UPDATE_COMPUTER }) : error;
  }
}

/** The most chats and events an agent's page reads. */
const PAGE_CHATS = 50;
const PAGE_EVENTS = 50;

const hiredOf = (bot: BotInfo): Hired => ({ id: bot.id, name: bot.name, template: bot.template ?? null });

/** What waits for the person: its open questions and its unread failures; without the events (an older vth) its chats say it. */
function needsOf(events: readonly AgentEventInfo[] | null, chats: readonly ChatSession[]): AgentNeed[] {
  const asked = chats
    .filter((chat) => chat.work?.state === "waiting")
    .map((chat): AgentNeed => ({ id: chat.id, kind: "approval", title: chat.title, at: chat.work?.needs?.at ?? chat.updated_at, session: chat.id }));
  if (events === null) {
    return asked;
  }
  const chatsAsked = new Set(asked.map((need) => need.session));
  const told = events
    .filter((event) => !event.read && event.kind !== "finished" && !(event.session !== null && chatsAsked.has(event.session)))
    .map((event): AgentNeed => ({ id: event.id, kind: event.kind === "failed" ? "failed" : "approval", title: event.title, at: event.at, session: event.session }));
  return [...asked, ...told];
}

export function createAgentsClient(transport: Transport | null): AgentsClient {
  if (transport === null) {
    return {
      sessions: unpaired,
      agents: unpaired,
      harnesses: unpaired,
      models: unpaired,
      page: unpaired,
      memory: unpaired,
      memoryFile: unpaired,
      skills: unpaired,
      skill: unpaired,
      soul: unpaired,
      templates: unpaired,
      roster: unpaired,
      create: unpaired,
      hire: unpaired,
      edit: unpaired,
      turn: unpaired,
      remove: unpaired,
      renewHome: unpaired,
      setSkill: unpaired,
      saveSoul: unpaired,
      runNow: unpaired,
    };
  }
  const { sessions, agents, harnesses, models } = createChatsApi(transport);
  const bots = async (signal?: AbortSignal) => (await read<BotsList>(transport, argv.botsList(), signal)).items ?? [];
  const chatsOf = async (id: string, signal?: AbortSignal) =>
    (await read<{ items?: ChatSession[] }>(transport, argv.chatSessionsList(PAGE_CHATS, flagValue(id, ["chat", "sessions"])), signal)).items ?? [];
  return {
    sessions,
    agents,
    harnesses,
    models,

    async page(id, signal) {
      const [shown, listed, departments, chats, schedules, events] = await Promise.all([
        read<BotInfo>(transport, argv.botsShow(id), signal),
        // What it does now and the name of its head: a failure here costs only them.
        bots(signal).catch(() => [] as BotInfo[]),
        read<DepartmentsList>(transport, argv.departmentsList(), signal).catch(() => null),
        chatsOf(id, signal),
        read<SchedulesList>(transport, argv.schedulesList(id), signal),
        read<ActivityListResult>(transport, argv.activityList({ limit: PAGE_EVENTS, agent: flagValue(id, ["activity", "list"]) }), signal).catch(() => null),
      ]);
      const own = listed.find((bot) => bot.id === id);
      const department = departments?.items?.find((entry) => entry.id === shown.department);
      const above = shown.kind === "father" ? undefined : department?.head && department.head !== id ? department.head : listed.find((bot) => bot.kind === "father")?.id;
      return {
        agent: agentOf({ ...shown, ...(own ? { replying: own.replying ?? false, paused: own.paused ?? false } : {}) }),
        department: department?.name ?? null,
        lead: listed.find((bot) => bot.id === above)?.name ?? null,
        chats: chats.map((chat) => ({
          id: chat.id,
          title: chat.title,
          home: chat.home === true,
          updated_at: chat.updated_at,
          message_count: chat.message_count,
          schedule_id: chat.schedule_id ?? null,
          working: chat.work?.state === "working",
        })),
        needs: needsOf(events?.items.filter((item): item is AgentEventInfo => item.type === "agent") ?? null, chats),
        schedules: schedules.items ?? [],
        skills: shown.stats.skills,
      };
    },

    memory: (id, signal) => read<MemoryList>(transport, argv.botsMemoryList(id), signal),
    memoryFile: (id, file, signal) => read<MemoryFile>(transport, argv.botsMemoryShow(id, file), signal),
    async skills(id, signal) {
      const { items, hidden } = await readNew<BotSkillsList>(transport, argv.botsSkillsList(id), signal);
      return [...items, ...(hidden ?? [])];
    },
    skill: (id, name, signal) => readNew<BotSkillText>(transport, argv.botsSkillsShow(id, name), signal),
    soul: (id, signal) => readNew<BotSoul>(transport, argv.botsSoulShow(id), signal),
    templates: async (signal) => (await readNew<{ items?: BotTemplateInfo[] }>(transport, argv.botsTemplatesList(), signal)).items ?? [],
    roster: async (signal) => (await bots(signal)).map(hiredOf),

    async create({ name, description, template, harness, model, level }, tap) {
      const args = argv.botsCreate({
        name,
        ...(description === "" ? {} : { description }),
        ...(harness === null ? {} : { harness }),
        ...(model === null ? {} : { model }),
        ...(level === null ? {} : { reasoning: level }),
        ...(template === null ? {} : { template }),
      });
      return agentOf(await change<BotInfo>(transport, args, tap));
    },
    hire: async (template, tap) => ({ ...hiredOf(await change<BotInfo>(transport, argv.botsCreate({ template }), tap)), template }),
    async edit(id, { engine, ...words }, tap) {
      const args = argv.botsEdit(id, { ...words, ...(engine ? { harness: engine.harness, model: engine.model, reasoning: engine.level } : {}) });
      return agentOf(await change<BotInfo>(transport, args, tap));
    },
    turn: async (id, on, tap) => agentOf(await change<BotInfo>(transport, argv.botsTurn(id, on), tap)),
    remove: async (id, tap) => void (await change(transport, argv.botsDelete(id), tap)),
    renewHome: async (id, home, tap) => void (await change(transport, argv.chatSessionsRenew(flagValue(id, ["chat", "sessions"]), flagValue(home, ["chat", "sessions"])), tap)),
    setSkill: async (id, skill, on, tap) => void (await change(transport, argv.botsSkillsTurn(id, skill, on), tap)),
    saveSoul: (id, text, sha256, tap) => change<BotSoul>(transport, argv.botsSoulSet(id, sha256), tap, text),
    runNow: (id, schedule, tap) => runScheduleNow(transport, id, schedule, undefined, tap),
  };
}
