import type { CliEvent, Envelope, StreamHandle, Transport } from "../../../api/transport";
import type { BotInfo, ChatMessage, ChatSession, Department, HarnessInfo, RunInfo, ScheduleDetail, ScheduleInfo } from "../../../api/types";
import { makePc, type Answer, type Pc } from "../../runs/__tests__/pc";

// A paired PC for the tests of the Bots tab and Chat: every answer has the shape the CLI sends, keyed by the command
// and its subcommand, and every call (run or stream) is kept so a test reads exactly what was sent.

const NOW = Date.now();
export const ago = (minutes: number): string => new Date(NOW - minutes * 60_000).toISOString();
export const ahead = (minutes: number): string => new Date(NOW + minutes * 60_000).toISOString();

export function botInfo(id: string, overrides: Partial<BotInfo> = {}): BotInfo {
  return {
    id,
    name: id.replace(/^./, (c) => c.toUpperCase()),
    description: `The ${id} bot.`,
    kind: "bot",
    enabled: true,
    department: "research",
    is_head: false,
    harness: { name: "claude", model: "sonnet", reasoning: null, extra_args: [] },
    platform_access: "read",
    dir: `/bots/${id}`,
    created_at: ago(9000),
    updated_at: ago(60),
    stats: { skills: 2, memory_files: 2, memory_bytes: 2048, files: 3, files_bytes: 900, over_limit: false },
    ...overrides,
  };
}

export const BOTS: BotInfo[] = [
  botInfo("father", { name: "Chief of staff", kind: "father", department: null, is_head: true, description: "Runs the desk." }),
  botInfo("scout", { name: "Scout", is_head: true, description: "Finds ideas." }),
  botInfo("analyst", { name: "Analyst", description: "Checks the numbers." }),
  botInfo("trader", { name: "Trader", department: "desk", is_head: true, enabled: false, description: "Places orders.", harness: { name: null, model: null, reasoning: null, extra_args: [] } }),
  botInfo("loner", { name: "Loner", department: null, description: "No department." }),
];

export const DEPARTMENTS: Department[] = [
  { id: "research", name: "Research", description: "", head: "scout", members: ["scout", "analyst"], position: 1, created_at: ago(9000), updated_at: ago(9000) },
  { id: "desk", name: "Trading desk", description: "", head: "trader", members: ["trader"], position: 2, created_at: ago(9000), updated_at: ago(9000) },
];

export function session(id: string, overrides: Partial<ChatSession> = {}): ChatSession {
  return {
    id,
    harness: "claude",
    model: "sonnet",
    reasoning: null,
    conversation_id: null,
    title: `Chat ${id}`,
    created_at: ago(100),
    updated_at: ago(10),
    message_count: 2,
    bot_id: null,
    schedule_id: null,
    ...overrides,
  };
}

export const SESSIONS: ChatSession[] = [
  session("s_scout_new", { title: "Ideas for Friday", bot_id: "scout", updated_at: ago(5) }),
  session("s_scout_old", { title: "Older ideas", bot_id: "scout", updated_at: ago(500), message_count: 8 }),
  session("s_analyst", { title: "Sharpe check", bot_id: "analyst", updated_at: ago(30), schedule_id: "morning" }),
  session("s_plain", { title: "Plain question", bot_id: null, updated_at: ago(60) }),
];

export function message(id: string, session_id: string, role: "user" | "assistant", content: string, minutes = 5): ChatMessage {
  return { id, session_id, role, content, created_at: ago(minutes), usage: role === "assistant" ? { input_tokens: 12, output_tokens: 34 } : null };
}

export const MESSAGES: ChatMessage[] = [message("m_1", "s_scout_new", "user", "What looks good this week?", 6), message("m_2", "s_scout_new", "assistant", "Momentum in the large caps.", 5)];

export function harness(name: string, overrides: Partial<HarnessInfo> = {}): HarnessInfo {
  return { name, display_name: name, status: "ready", detected: true, path: null, version: null, enabled: true, default_model: "default", extra_args: [], login_hint: null, ...overrides };
}

export const HARNESSES: HarnessInfo[] = [harness("codex", { status: "not_detected", detected: false }), harness("claude"), harness("gemini")];

export function schedule(id: string, overrides: Partial<ScheduleInfo> = {}): ScheduleInfo {
  return {
    bot_id: "analyst",
    id,
    name: `Schedule ${id}`,
    prompt: "Summarise the open positions.",
    trigger: { kind: "repeat", repeat: "weekdays", time: "08:00", days: [], month_day: null, timezone: "Asia/Ho_Chi_Minh" },
    trigger_text: "Every weekday at 08:00 (UTC)",
    enabled: true,
    status: "active",
    harness: null,
    model: null,
    reasoning: null,
    misfire: "run-once",
    catchup_minutes: 60,
    timeout_minutes: 30,
    fires_per_day: 1,
    next_run_at: ahead(600),
    last_run: { run_id: "run_1", status: "ok", started_at: ago(600), finished_at: ago(598) },
    recent_runs: [],
    created_at: ago(9000),
    updated_at: ago(60),
    created_by: "user",
    ...overrides,
  };
}

export const SCHEDULES: ScheduleInfo[] = [schedule("morning"), schedule("evening", { enabled: false, status: "paused", next_run_at: null, name: "Evening wrap" })];

export function runInfo(run_id: string, overrides: Partial<RunInfo> = {}): RunInfo {
  return {
    run_id,
    bot_id: "analyst",
    schedule_id: "morning",
    trigger: "schedule",
    actor: "scheduler",
    due_at: ago(601),
    started_at: ago(600),
    finished_at: ago(598),
    status: "ok",
    reason: null,
    late_seconds: 0,
    missed_count: 0,
    session_id: "s_analyst",
    message_id: "m_9",
    error: null,
    duration_ms: 120_000,
    ...overrides,
  };
}

export const RUNS: RunInfo[] = [
  runInfo("run_3", { status: "failed", error: { code: "TIMEOUT", message: "The harness did not answer." }, started_at: ago(60), session_id: null }),
  runInfo("run_2", { schedule_id: "evening", started_at: ago(300) }),
  runInfo("run_1"),
];

const scheduleOf = (argv: string[]): ScheduleInfo => SCHEDULES.find((entry) => entry.id === argv[argv.length - 1]) ?? schedule(argv[argv.length - 1] ?? "morning");

const memory = { bot_id: "analyst", items: [{ file: "notes.md", bytes: 1200, sha256: "a", updated_at: ago(90) }, { file: "ideas.md", bytes: 848, sha256: "b", updated_at: ago(200) }], total_bytes: 2048, limit_bytes: 1_048_576, over_limit: false };

/** Every command of the Bots tab and Chat, answered as the CLI does; a test replaces what it needs. */
export function botsPc(extra: Record<string, Answer> = {}): Pc {
  return makePc({
    "bots list": { items: BOTS, total: BOTS.length },
    "bots show": (argv: string[]) => BOTS.find((bot) => bot.id === argv[argv.length - 1]) ?? BOTS[0],
    "departments list": { items: DEPARTMENTS, unassigned: ["loner"] },
    "bots memory": memory,
    "chat sessions list": (argv: string[]) => {
      const at = argv.indexOf("--bot");
      return { items: at >= 0 ? SESSIONS.filter((entry) => entry.bot_id === argv[at + 1]) : SESSIONS };
    },
    "chat sessions show": (argv: string[]) => {
      const id = argv[argv.length - 1] ?? "";
      return { session: SESSIONS.find((entry) => entry.id === id) ?? SESSIONS[0], messages: MESSAGES.filter((entry) => entry.session_id === id) };
    },
    "chat sessions new": (argv: string[]) => {
      const at = argv.indexOf("--bot");
      return session("s_new", at >= 0 ? { bot_id: argv[at + 1] ?? null, title: "New chat" } : { title: "New chat" });
    },
    "chat harnesses": { items: HARNESSES },
    "chat search": { query: "sharpe", items: [{ message_id: "m_5", session_id: "s_analyst", session_title: "Sharpe check", harness: "claude", model: "sonnet", role: "assistant", content: "The sharpe ratio is 1.4 over the quarter.", created_at: ago(30) }] },
    "bots schedules list": { items: SCHEDULES, total: SCHEDULES.length, scheduler: { enabled: true, running: true } },
    "bots schedules show": (argv: string[]) => ({ ...(SCHEDULES.find((entry) => entry.id === argv[argv.length - 1]) ?? SCHEDULES[0]), next_runs: [ahead(600), ahead(2040)] }) as ScheduleDetail,
    "bots schedules runs": (argv: string[]) => ({ bot_id: "analyst", schedule_id: argv.includes("--") && argv.length > 5 ? "morning" : null, items: RUNS, total: RUNS.length }),
    "bots schedules pause": (argv: string[]) => ({ scope: "one", schedule: { ...scheduleOf(argv), enabled: false, status: "paused", next_run_at: null, next_runs: [] }, scheduler_enabled: true }),
    "bots schedules resume": (argv: string[]) => ({ scope: "one", schedule: { ...scheduleOf(argv), enabled: true, status: "active", next_run_at: ahead(600), next_runs: [ahead(600)] }, scheduler_enabled: true }),
    ...extra,
  });
}

// ------------------------------------------------------------------------------------------------ streams

export interface FakeStream {
  transport: Transport;
  /** The argv of every call that was streamed. */
  streamed: () => string[][];
  attached: () => { callId: string; after: number }[];
  /** Feed an event to the stream that is open. */
  emit: (event: CliEvent) => void;
  /** End the open stream with this envelope, or fail it. */
  finish: (envelope: Envelope) => void;
  fail: (error: unknown) => void;
  cancels: jest.Mock;
  attachCancels: jest.Mock;
}

/** A transport whose `run` is the PC's and whose `stream`/`attach` a test drives event by event. */
export function withStreams(pc: Pc): FakeStream {
  const calls: string[][] = [];
  const attaches: { callId: string; after: number }[] = [];
  let onEvent: (event: CliEvent) => void = () => undefined;
  let settle: { resolve: (envelope: Envelope) => void; reject: (error: unknown) => void } = { resolve: () => undefined, reject: () => undefined };
  const cancels = jest.fn(async () => undefined);
  const attachCancels = jest.fn(async () => undefined);
  const open = (cancel: jest.Mock, listener: (event: CliEvent) => void): StreamHandle => {
    onEvent = listener;
    const done = new Promise<Envelope>((resolve, reject) => {
      settle = { resolve, reject };
    });
    done.catch(() => undefined);
    return { callId: Promise.resolve("call_1"), cancel, done };
  };
  const transport = {
    run: pc.transport.run.bind(pc.transport),
    stream: jest.fn((argv: string[], listener: (event: CliEvent) => void) => {
      calls.push(argv);
      return open(cancels, listener);
    }),
    attach: jest.fn((callId: string, after: number, listener: (event: CliEvent) => void) => {
      attaches.push({ callId, after });
      return open(attachCancels, listener);
    }),
  } as unknown as Transport;
  return {
    transport,
    streamed: () => calls,
    attached: () => attaches,
    emit: (event) => onEvent(event),
    finish: (envelope) => settle.resolve(envelope),
    fail: (error) => settle.reject(error),
    cancels,
    attachCancels,
  };
}
