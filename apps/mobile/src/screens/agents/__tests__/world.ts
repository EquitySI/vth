import { RemoteError } from "../../../api/errors";
import type { Envelope, RunOptions, Transport } from "../../../api/transport";
import type { ActivityListResult, BotInfo, BotSkillInfo, BotTemplateInfo, ChatSession, HarnessInfo, RunInfo, ScheduleInfo } from "../../../api/types";
import { DEPARTMENTS, HARNESSES, ago, ahead, botInfo, schedule, session } from "../../shared/__tests__/botsPc";

// A computer with agents, in memory: it makes, changes and deletes them as the real one does, keeps every call, runs a
// request id once, and loses an answer when a test says so.

export interface Sent {
  argv: string[];
  requestId: string | undefined;
  stdin: string | undefined;
}

/** What happens to one command that changes something. */
export type Break =
  /** It never arrived. */
  | "lost-before"
  /** It ran, and its answer was lost. */
  | "lost-after"
  /** The computer said no. */
  | "refused"
  | null;

export function template(id: string, over: Partial<BotTemplateInfo> = {}): BotTemplateInfo {
  const name = id.replace(/-/g, " ").replace(/^./, (first) => first.toUpperCase());
  return {
    id,
    version: 1,
    name,
    description: `Does the work of the ${name.toLowerCase()}.`,
    skills: ["platform-help", "reports"],
    role: name,
    department: "Research",
    harness: "claude",
    model: "sonnet",
    head: false,
    reach: [],
    avatar: { style: 2, tint: 1 },
    available: true,
    reason: null,
    ...over,
  };
}

export const TEMPLATES: BotTemplateInfo[] = [
  template("quant-researcher"),
  template("risk-manager", { department: "Risk", head: true }),
  template("backtester"),
  template("execution-trader", { available: false, reason: "An agent cannot place orders yet." }),
];

export function skill(name: string, over: Partial<BotSkillInfo> = {}): BotSkillInfo {
  return { name, description: `How to use ${name}.`, bytes: 900, source: "builtin", valid: true, enabled: true, blocked_reason: null, new: false, overridden: null, ...over };
}

export const SKILLS: BotSkillInfo[] = [
  skill("weekly-fee-check", { source: "own", new: true }),
  skill("platform-help"),
  skill("broken-notes", { source: "own", valid: false, enabled: false, blocked_reason: "The file has no description." }),
  skill("schedules", { enabled: false }),
];

/** A digest that differs for each text; the real one is SHA-256. */
export const digest = (text: string): string => `d${[...text].reduce((sum, char) => (Math.imul(sum, 31) + char.charCodeAt(0)) >>> 0, 7).toString(16)}${text.length}`;

const SOUL = "# Soul\nI look at the numbers first.";

export const CHIEF = botInfo("father", { name: "Chief of staff", kind: "father", department: null, is_head: true, description: "Runs the desk." });

export interface World {
  transport: Transport;
  sent: Sent[];
  /** The changes among them. */
  changes: () => Sent[];
  commands: () => string[];
  bots: BotInfo[];
  souls: Map<string, string>;
  skills: BotSkillInfo[];
  templates: BotTemplateInfo[];
  schedules: ScheduleInfo[];
  chats: ChatSession[];
  harnesses: HarnessInfo[];
  scheduler: { enabled: boolean; running: boolean };
  /** The runs of every schedule, newest first. */
  runs: RunInfo[];
  /** The alerts and what the agents did, newest first. */
  activity: ActivityListResult["items"];
  /** The runs that were started from here and wait for their end. */
  streams: { argv: string[]; requestId: string | undefined; cancelled: boolean; end: (envelope?: Envelope) => void; fail: (error: unknown) => void }[];
  /** Asked for each change before it runs. */
  breaks: (argv: string[]) => Break;
  /** Nothing answers any more. */
  down: boolean;
  /** Commands that wait until a test lets them go. */
  held: { match: ((argv: string[]) => boolean) | null; release: () => void };
  /** Answers of a test in place of the world's own, by the first words of the command. */
  answers: Map<string, (sent: Sent) => unknown>;
}

const refusal = (code: string, message: string, details = {}): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message, details } });
const READS = /^(bots (list|show)|bots (memory|skills|soul|templates) (list|show)|bots schedules (list|show|runs|status|preview)|departments list|chat (sessions (list|show)|harnesses list|models|search)|activity list|alerts list|connectors|live drift)/;

export function world(over: Partial<Pick<World, "bots" | "templates" | "schedules" | "chats" | "skills">> = {}): World {
  const answered = new Map<string, { argv: string; envelope: Envelope }>();
  let let_go: () => void = () => undefined;
  let gate: Promise<void> | null = null;
  const state: World = {
    transport: null as unknown as Transport,
    sent: [],
    changes: () => state.sent.filter(({ argv }) => !READS.test(argv.join(" "))),
    commands: () => state.changes().map(({ argv }) => argv.join(" ")),
    bots: over.bots ?? [CHIEF, botInfo("scout", { name: "Scout", department: "research", description: "Finds ideas." }), botInfo("lead", { name: "Research lead", department: "research", is_head: true })],
    souls: new Map(),
    skills: over.skills ?? SKILLS.map((entry) => ({ ...entry })),
    templates: over.templates ?? TEMPLATES,
    schedules: over.schedules ?? [schedule("morning", { bot_id: "scout", name: "Morning note" }), schedule("weekly", { bot_id: "scout", name: "Weekly summary", enabled: false, status: "paused", next_run_at: null })],
    chats: over.chats ?? [session("s_home", { title: "Home", bot_id: "scout", home: true, updated_at: ago(200) }), session("s_idea", { title: "Ideas for Friday", bot_id: "scout", updated_at: ago(5) })],
    harnesses: HARNESSES,
    scheduler: { enabled: true, running: true },
    runs: [],
    activity: [],
    streams: [],
    breaks: () => null,
    down: false,
    held: { match: null, release: () => let_go() },
    answers: new Map(),
  };

  const flag = (argv: string[], name: string): string | undefined => {
    const at = argv.indexOf(name);
    return at >= 0 && at < (argv.indexOf("--") < 0 ? argv.length : argv.indexOf("--")) ? argv[at + 1] : undefined;
  };
  const soulOf = (id: string) => state.souls.get(id) ?? SOUL;
  const soul = (id: string) => ({ bot: id, file: "SOUL.md", text: soulOf(id), bytes: soulOf(id).length, sha256: digest(soulOf(id)), default: !state.souls.has(id) });
  const put = (id: string, part: Partial<BotInfo>) => {
    state.bots = state.bots.map((bot) => (bot.id === id ? { ...bot, ...part } : bot));
    return state.bots.find((bot) => bot.id === id);
  };

  function answer({ argv, stdin }: Sent): unknown {
    const at = argv.indexOf("--");
    const [id = "", second = ""] = at < 0 ? [] : argv.slice(at + 1);
    const command = argv.slice(0, argv.findIndex((word) => word.startsWith("-")) < 0 ? argv.length : argv.findIndex((word) => word.startsWith("-"))).join(" ");
    const bot = state.bots.find((entry) => entry.id === id);
    const missing = refusal("BOT_NOT_FOUND", `bot '${id}' not found`);
    switch (command) {
      case "bots list":
        return { items: state.bots, total: state.bots.length };
      case "bots show":
        return bot ?? missing;
      case "departments list":
        return { items: DEPARTMENTS, unassigned: [] };
      case "bots templates list":
        return { items: state.templates, total: state.templates.length };
      case "bots create": {
        const from = state.templates.find((entry) => entry.id === flag(argv, "--template"));
        const name = flag(argv, "--name") ?? from?.name ?? "Bot";
        const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "-");
        const taken = state.bots.map((entry) => entry.id);
        const made = [base, ...Array.from({ length: 9 }, (_, index) => `${base}-${index + 2}`)].find((word) => !taken.includes(word)) as string;
        const info = botInfo(made, { name, description: flag(argv, "--description") ?? from?.description ?? "", department: null, template: from?.id ?? null, harness: { name: flag(argv, "--harness") ?? from?.harness ?? null, model: flag(argv, "--model") ?? from?.model ?? null, reasoning: flag(argv, "--reasoning") ?? null, extra_args: [] } });
        state.bots = [...state.bots, info];
        return info;
      }
      case "bots edit": {
        if (!bot) {
          return missing;
        }
        const harness = { ...bot.harness, name: flag(argv, "--harness") ?? bot.harness.name, model: argv.includes("--clear-model") ? null : (flag(argv, "--model") ?? bot.harness.model), reasoning: argv.includes("--clear-reasoning") ? null : (flag(argv, "--reasoning") ?? bot.harness.reasoning) };
        return put(id, { name: flag(argv, "--name") ?? bot.name, description: flag(argv, "--description") ?? bot.description, harness });
      }
      case "bots enable":
      case "bots disable":
        return bot ? put(id, { enabled: command === "bots enable" }) : missing;
      case "bots delete":
        if (!bot) {
          return missing;
        }
        state.bots = state.bots.filter((entry) => entry.id !== id);
        state.schedules = state.schedules.filter((entry) => entry.bot_id !== id);
        return { id, deleted: true, purged: false, trash: `bots/.trash/${id}` };
      case "bots skills list":
        return { bot_id: id, items: state.skills.filter((entry) => entry.overridden === null), hidden: state.skills.filter((entry) => entry.overridden !== null) };
      case "bots skills show":
        return { name: second, description: "", text: `---\nname: ${second}\n---\n# ${second}\nRead the fees of the week.`, bytes: 60, sha256: "a", updated_at: null };
      case "bots skills enable":
      case "bots skills disable":
        state.skills = state.skills.map((entry) => (entry.name === second ? { ...entry, enabled: command === "bots skills enable" } : entry));
        return { bot_id: id, name: second, enabled: command === "bots skills enable", changed: true };
      case "bots soul show":
        return soul(id);
      case "bots soul set":
        if (flag(argv, "--if-match") !== digest(soulOf(id))) {
          return refusal("BOT_CONFLICT", "SOUL.md was changed since it was read", { current: digest(soulOf(id)) });
        }
        state.souls.set(id, stdin ?? "");
        return soul(id);
      case "bots memory list":
        return { bot_id: id, items: [{ file: "MEMORY.md", bytes: 840, sha256: "a", updated_at: ago(90) }, { file: "momentum-notes.md", bytes: 12_400, sha256: "b", updated_at: ago(2_000) }], total_bytes: 13_240, limit_bytes: 1_048_576, over_limit: false };
      case "bots memory show":
        return { bot_id: id, file: second, text: `# ${second}\nWhat I keep.`, bytes: 30, sha256: "a", updated_at: ago(90) };
      case "chat sessions list": {
        const of = flag(argv, "--bot");
        return { items: state.chats.filter((chat) => of === undefined || chat.bot_id === of) };
      }
      case "chat sessions renew":
        return { home: session("s_home_2", { home: true, bot_id: flag(argv, "--bot") ?? null }), previous: null };
      case "chat harnesses list":
        return { items: state.harnesses };
      case "chat models":
        return { items: [{ id: "sonnet", name: "Sonnet", description: "For everyday work", is_default: true, reasoning_levels: ["low", "high"] }, { id: "opus", name: "Opus", description: "For hard work", is_default: false, reasoning_levels: ["low", "high"] }] };
      case "bots schedules list": {
        const items = state.schedules.filter((entry) => id === "" || entry.bot_id === id);
        return { items, total: items.length, scheduler: state.scheduler };
      }
      case "bots schedules show": {
        const found = state.schedules.find((entry) => entry.bot_id === id && entry.id === second);
        return found ? { ...found, next_runs: found.enabled ? [ahead(600), ahead(2040)] : [] } : refusal("SCHEDULE_NOT_FOUND", `schedule '${second}' not found`);
      }
      case "bots schedules runs": {
        const items = state.runs.filter((entry) => entry.bot_id === id && (second === "" || entry.schedule_id === second));
        return { bot_id: id, schedule_id: second || null, items, total: items.length };
      }
      case "bots schedules status":
        return { ...state.scheduler, holder: null, max_concurrent_runs: 2, default_timezone: "Asia/Ho_Chi_Minh", active_runs: [], counts: { schedules: state.schedules.length, active: 1, paused: 1, done: 0 } };
      case "bots schedules preview": {
        const minutes = everyMinutes(flag(argv, "--every"));
        const perDay = minutes === null ? 1 : Math.floor(1440 / minutes);
        return { trigger: null, trigger_text: whenText(argv, minutes), fires_per_day: perDay, next_runs: [1, 2, 3, 4, 5].map((step) => ahead(step * (minutes ?? 1440))) };
      }
      case "bots schedules add": {
        const name = flag(argv, "--name") ?? "Schedule";
        const minutes = everyMinutes(flag(argv, "--every"));
        const made = schedule(name.toLowerCase().replace(/[^a-z0-9]+/g, "-"), { bot_id: id, name, prompt: stdin ?? "", trigger_text: whenText(argv, minutes), enabled: !argv.includes("--paused"), status: argv.includes("--paused") ? "paused" : "active", fires_per_day: minutes === null ? 1 : Math.floor(1440 / minutes) });
        state.schedules = [...state.schedules, made];
        return { ...made, next_runs: [] };
      }
      case "bots schedules pause":
      case "bots schedules resume": {
        const on = command === "bots schedules resume";
        if (argv.includes("--all")) {
          state.scheduler = { ...state.scheduler, enabled: on };
          return { scope: "all", schedule: null, scheduler_enabled: on };
        }
        state.schedules = state.schedules.map((entry) => (entry.bot_id === id && entry.id === second ? { ...entry, enabled: on, status: on ? "active" : "paused", next_run_at: on ? ahead(600) : null } : entry));
        return { scope: "one", schedule: { ...state.schedules.find((entry) => entry.bot_id === id && entry.id === second), next_runs: [] }, scheduler_enabled: state.scheduler.enabled };
      }
      case "activity list": {
        const of = flag(argv, "--agent");
        const items = state.activity.filter((item) => of === undefined || item.agent_id === of);
        return { unread: state.activity.filter((item) => !item.read).length, total: items.length, items };
      }
      case "alerts list": {
        const items = state.activity.flatMap((item) => (item.type === "alert" ? [{ ...item, subject: item.title, time: item.at, read_at: item.read ? item.at : null, ref: item.id }] : []));
        return { unread: items.filter((item) => !item.read).length, total: items.length, worst: null, newest: items[0]?.id ?? null, next: null, items };
      }
      case "activity read":
      case "alerts read": {
        const ids = argv.slice(at + 1);
        const seq = (item: string) => Number(item.slice(3));
        const hit = (item: string) => ids.some((one) => one === item || (argv.includes("--through") && one.slice(0, 3) === item.slice(0, 3) && seq(item) < seq(one)));
        const marked = state.activity.filter((item) => !item.read && hit(item.id)).length;
        state.activity = state.activity.map((item) => (hit(item.id) ? { ...item, read: true } : item));
        return { marked, unread: state.activity.filter((item) => !item.read).length };
      }
      default:
        return refusal("NOT_FOUND", `no answer for ${command}`);
    }
  }

  const run = async (argv: string[], options?: RunOptions): Promise<Envelope> => {
    const sent: Sent = { argv, requestId: options?.requestId, stdin: options?.stdin };
    state.sent.push(sent);
    if (state.held.match?.(argv)) {
      gate ??= new Promise((resolve) => {
        let_go = () => {
          gate = null;
          resolve();
        };
      });
      await gate;
    }
    await Promise.resolve();
    if (state.down) {
      throw new RemoteError("NETWORK", "The connection to the PC was lost.");
    }
    const reads = READS.test(argv.join(" "));
    const broken = reads ? null : state.breaks(argv);
    if (broken === "lost-before") {
      throw new RemoteError("NETWORK", "The connection to the PC was lost.");
    }
    const known = sent.requestId === undefined ? undefined : answered.get(sent.requestId);
    let envelope: Envelope;
    if (known) {
      envelope = known.argv === argv.join("\n") ? known.envelope : refusal("REQUEST_ID_REUSED", "this request id was used for another command");
    } else {
      const own = [...state.answers].find(([words]) => argv.join(" ").startsWith(words))?.[1];
      const data = broken === "refused" ? refusal("BOT_INVALID", "The computer said no.") : own ? own(sent) : answer(sent);
      envelope = typeof data === "object" && data !== null && "ok" in data && data.ok === false ? (data as Envelope) : { ok: true, schema: "vt.test.v1", data };
      if (!reads && sent.requestId !== undefined) {
        answered.set(sent.requestId, { argv: argv.join("\n"), envelope });
      }
    }
    if (broken === "lost-after") {
      throw new RemoteError("NETWORK", "The connection to the PC was lost.");
    }
    return envelope;
  };
  // A run that is started from here goes on until a test ends it, or until it is stopped.
  const stream: Transport["stream"] = (argv, _onEvent, options) => {
    state.sent.push({ argv, requestId: options?.requestId, stdin: undefined });
    let settle: { resolve: (envelope: Envelope) => void; reject: (error: unknown) => void } | null = null;
    const done = new Promise<Envelope>((resolve, reject) => {
      settle = { resolve, reject };
    });
    const entry: World["streams"][number] = {
      argv,
      requestId: options?.requestId,
      cancelled: false,
      end: (envelope = { ok: true, schema: "vt.test.v1", data: {} }) => settle?.resolve(envelope),
      fail: (error) => settle?.reject(error),
    };
    state.streams.push(entry);
    const cancel = async () => {
      entry.cancelled = true;
      entry.end(refusal("CANCELLED", "The run was stopped."));
    };
    return { callId: Promise.resolve("call_1"), cancel, done };
  };
  state.transport = { run, stream } as unknown as Transport;
  return state;
}

/** `30m`, `2h` or `1d` in minutes. */
function everyMinutes(every: string | undefined): number | null {
  const [, count, unit] = /^(\d+)([mhd])$/.exec(every ?? "") ?? [];
  return count === undefined ? null : Number(count) * (unit === "m" ? 1 : unit === "h" ? 60 : 1440);
}

/** The time of a schedule in words. */
const whenText = (argv: string[], minutes: number | null): string => (minutes === null ? `Every weekday at ${argv[argv.indexOf("--time") + 1]}` : `Every ${minutes} minutes`);

/** A small stream of numbers that is the same in every run. */
export function numbers(seed: number) {
  let state = seed;
  return (to: number) => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return (state >>> 8) % to;
  };
}

export const CASES = Number(process.env["LOGIC_CASES"] ?? 500);
