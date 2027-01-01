import { ApiError as CliApiError, opt, run, stream } from "../../api/cli";
import { botEdit, botsList } from "../../api/bots";
import {
  chatHarnessesList,
  chatModels,
  chatPictures,
  chatSearch,
  chatSessionDelete,
  chatSessionNew,
  chatSessionRename,
  chatSessionShow,
  chatSessions,
  type ChatMessage,
  type ChatSession as CliSession,
  type HarnessInfo,
} from "../../api/chat";
import { datasetsList } from "../../api/datasets";
import type { DockContextEvent, DockMessage, DockSession } from "../../api/dock-types";
import { runsList } from "../../api/runs";
import { scheduleRuns, schedulesList } from "../../api/schedules";
import { readRemote } from "../../api/shell";
import { sessionRenew } from "../../api/dock";
import type {
  ChatApi,
  ChatBotChoice,
  ChatContext,
  ChatEvent,
  ChatMessageRow,
  ChatSearchHit,
  ChatSession,
  ChatView,
  HarnessChoice,
  ModelDetail,
  NewChatInput,
  PageContextChoice,
  SendResult,
  ChatTurn,
  StoredItem,
  TurnUsage,
} from "../../design/contract/chat";
import { IDLE_TURN } from "../../design/contract/chat";
import { apiError } from "../../design/contract/common";
import type { ReplyPicture } from "../../design/primitives";
import { facesOf } from "../bots/agentsClient";
import { artOf, type AgentFace } from "../bots/agentsData";
import { NBSP } from "./format";
import { itemOfEvent, rowKey, storedItems } from "./items";
import { isMissing, missingOf, providerRows, stateOf, type HarnessRow, type MissingHarness } from "./providers";

// The design's `ChatApi` over the commands of Chat (Spec 16 section 18.24, Spec 29): `chat sessions list|show|new|
// rename|delete|renew`, `chat search`, `chat harnesses` with `chat models`, and the streamed `chat send` with the rows of
// its turn (UX11-22). Nothing here is mock
// data. The PC pushes no events: `subscribe` reads the open chat every 2 s while a turn another window sent runs in it,
// and sends what is new. That such a turn began, and a message of another client, arrive with the next read of the page.

/** The newest rows of `runs list` and `data list` that Attach offers. */
export const ATTACH_ROWS = 5;
/** The sessions the list shows (Spec 16 section 18.24). */
export const SESSION_LIMIT = 100;
/** How often a chat is read while a turn another window sent runs in it. */
export const LIVE_READ_MS = 2_000;

/** What an empty chat offers when the PC (an older one) suggests nothing; one fills the composer. */
export const SUGGESTIONS: readonly string[] = ["How did paper do overnight?", "Explain the drawdown of my last run", "What should I look at first today?"];

/** The error of a call as the screens show it: the CLI's code and message stay. */
export function asChatError(error: unknown): unknown {
  if (error instanceof CliApiError) {
    return apiError(error.kind, error.message, { problems: error.problems.map((message) => ({ field: "", message })), command: "chat" });
  }
  if (error instanceof Error && error.name === "ApiError") {
    return error;
  }
  return apiError("NETWORK", "Cannot reach the PC.", { retryable: true });
}

async function guard<T>(call: () => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asChatError(error);
  }
}

/** The schedule that opened a session, and whether it ran on its time or by hand. */
export interface ScheduleOpened {
  name: string;
  trigger: "schedule" | "manual";
}

/** A session of the CLI as the design's `ChatSession`. A session list item carries `home` of the Home change. */
export function sessionOf(item: CliSession | DockSession, schedule?: ScheduleOpened | null): ChatSession {
  const home = "home" in item ? item.home === true : false;
  return {
    id: item.id,
    title: item.title,
    harness: item.harness,
    model: item.model,
    bot_id: item.bot_id,
    updated_at: item.updated_at,
    message_count: item.message_count,
    home,
    schedule_id: item.schedule_id,
    ...(item.schedule_id && schedule ? { schedule_run: { schedule_name: schedule.name, started_at: item.created_at, trigger: schedule.trigger } } : {}),
  };
}

/** What `start` and the stored message say about the page that went with a message: the facts, never the text. */
export function contextOf(value: DockContextEvent | null | undefined): ChatContext | null {
  if (!value) {
    return null;
  }
  return {
    url: value.url,
    kind: value.kind,
    summary: value.summary,
    bytes: value.bytes,
    truncated: value.truncated,
    redacted: value.redacted,
    sent_to: value.sent_to,
  };
}

export function messageOf(message: ChatMessage | DockMessage): ChatMessageRow {
  const stored = message as DockMessage;
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    created_at: message.created_at,
    harness: stored.harness ?? null,
    model: stored.model ?? null,
    context: contextOf(stored.context),
    usage: usageOf((message as { usage?: unknown }).usage),
    attachments: (message as ChatMessage).attachments?.map(({ name, kind, bytes, present }) => ({ name, kind, bytes, present })) ?? null,
    from_agent: (message as ChatMessage).from_agent ?? null,
  };
}

const number = (value: unknown): number | undefined => (typeof value === "number" && Number.isFinite(value) ? value : undefined);

/** The usage a harness reports; only the three figures the screens show. */
export function usageOf(value: unknown): TurnUsage | null {
  if (!value || typeof value !== "object") {
    return null;
  }
  const raw = value as Record<string, unknown>;
  const usage: TurnUsage = { input_tokens: number(raw.input_tokens), output_tokens: number(raw.output_tokens), total_cost_usd: number(raw.total_cost_usd) };
  return usage.input_tokens === undefined && usage.output_tokens === undefined && usage.total_cost_usd === undefined ? null : usage;
}

/** The turn of a chat that works for another window: its words come when it ends. */
const WORKING_TURN: ChatTurn = { state: "streaming", text: "", error: null };
const isWorking = (session: CliSession): boolean => session.work?.state === "working";

const isReady = (harness: HarnessInfo): boolean => harness.status === "ready";

function reasonOf(harness: HarnessInfo): string | null {
  if (isReady(harness)) {
    // The last turn said that nobody is signed in: it can be tried again, and the lists say so.
    return stateOf(harness) === "needs-login" ? "Sign-in needed" : null;
  }
  if (isMissing(harness)) {
    return "Its plugin is not installed";
  }
  if (harness.status === "disabled" || harness.enabled === false) {
    return "Turned off in Settings";
  }
  if (!harness.detected || harness.status === "not_detected") {
    return "Not found on this PC";
  }
  return harness.login_hint ? "Sign-in needed" : "Not ready";
}

/** The model details of a harness the view read; none when it has none. */
export function modelDetailsOf(harness: HarnessChoice | undefined): ModelDetail[] {
  return harness?.model_details ?? [];
}

function detailOf(model: { id: string; name?: string; description?: string; is_default?: boolean }): ModelDetail {
  const window = (model as { context_window?: unknown }).context_window;
  return {
    id: model.id,
    name: model.name || model.id,
    note: model.description ?? "",
    default: model.is_default === true,
    context_window: typeof window === "number" && Number.isFinite(window) && window > 0 ? window : null,
  };
}

/** A harness of the pickers; one whose plugin is not here says which plugin has it. */
export type ChatHarness = HarnessChoice & { missing?: MissingHarness | undefined };

/** The plugin a harness of the page needs, or null when something here serves it. */
export const missingIn = (harnesses: readonly HarnessChoice[], name: string): MissingHarness | null =>
  (harnesses.find((entry) => entry.name === name) as ChatHarness | undefined)?.missing ?? null;

/** The harnesses with their models, the ready ones first: "default", then the ids of `chat models` for a harness that can
 * answer. */
export async function harnessChoices(): Promise<ChatHarness[]> {
  const harnesses = providerRows((await chatHarnessesList()) as HarnessRow[]);
  return Promise.all(
    harnesses.map(async (harness): Promise<ChatHarness> => {
      const details = isReady(harness)
        ? await chatModels(harness.name).then(
            (found) => found.items.map(detailOf),
            () => [],
          )
        : [];
      return {
        name: harness.name,
        display_name: harness.display_name || harness.name,
        ready: isReady(harness),
        reason: reasonOf(harness),
        login_hint: harness.login_hint ?? null,
        models: ["default", ...details.map((model) => model.id).filter((id) => id !== "default")],
        model_details: details,
        ...(missingOf(harness) ? { missing: missingOf(harness) ?? undefined } : {}),
      };
    }),
  );
}

async function pageContexts(): Promise<PageContextChoice[]> {
  const [runs, datasets] = await Promise.all([
    runsList({ page_size: ATTACH_ROWS }).then((found) => found.runs, () => []),
    datasetsList().then((found) => found, () => []),
  ]);
  return [
    ...runs.slice(0, ATTACH_ROWS).map((row): PageContextChoice => ({
      kind: "run",
      url: `/research/runs/${encodeURIComponent(row.id)}`,
      label: row.id,
      detail: [row.alpha, row.dataset].filter((part) => part).join(" on ") || row.kind,
    })),
    ...datasets.slice(0, ATTACH_ROWS).map((row): PageContextChoice => ({
      kind: "dataset",
      url: `/research/datasets/${encodeURIComponent(row.id)}`,
      label: row.id,
      detail: [row.interval, row.rows === null ? null : `${row.rows.toLocaleString("en-US").replaceAll(",", NBSP)}${NBSP}rows`].filter((part) => part).join(", ") || "dataset",
    })),
  ];
}

/** What one page keeps between its reads: the agent of each chat the list has shown (a hit of a search does not name it),
 * the agents' pictures, and how each scheduled chat was started. None of them changes while the page is open. */
interface Known {
  owners: Map<string, string | null>;
  faces: Map<string, AgentFace | null>;
  triggers: Map<string, ScheduleOpened["trigger"]>;
}

const nothingKnown = (): Known => ({ owners: new Map(), faces: new Map(), triggers: new Map() });

/** The agents with their pictures; `bots avatar` is asked once for each. */
export async function botChoices(faces: Known["faces"], only?: string): Promise<ChatBotChoice[]> {
  const found = await botsList();
  const shown = found.items.filter((bot) => only === undefined || bot.id === only);
  const missing = shown.filter((bot) => !faces.has(bot.id)).map((bot) => bot.id);
  if (missing.length > 0) {
    const read = await facesOf(missing);
    for (const id of missing) {
      faces.set(id, read.get(id) ?? null);
    }
  }
  return shown.map((bot) => {
    const face = faces.get(bot.id) ?? null;
    return { id: bot.id, name: bot.name, enabled: bot.enabled, ...(face ? { avatar: artOf(bot.name, face), picture: face.src } : {}) };
  });
}

/** The schedule a session was opened by, by the name `bots schedules list` has (the id while the schedule is deleted), and
 * whether its run was started by hand. */
async function scheduleOf(session: CliSession, triggers: Known["triggers"]): Promise<ScheduleOpened | null> {
  if (!session.schedule_id || !session.bot_id) {
    return null;
  }
  const id = session.schedule_id;
  const bot = session.bot_id;
  const [found, run] = await Promise.all([
    schedulesList({ bot }).then((list) => list.items.find((item) => item.id === id) ?? null, () => null),
    triggers.has(session.id) ? null : scheduleRuns(bot, id).then((list) => list.items.find((item) => item.session_id === session.id) ?? null, () => null),
  ]);
  if (run) {
    triggers.set(session.id, run.trigger);
  }
  return { name: found?.name ?? id, trigger: triggers.get(session.id) ?? "schedule" };
}

/** The chats, and with the chat of one agent the session of another agent that was asked for and is not shown.
 * `no_harness`: the PC serves no harness at all, so no chat can be answered; a read that failed does not say so. */
export type ScopedView = ChatView & { instead_of?: string | null | undefined; no_harness?: boolean | undefined };

/** The chats and the open one. `asked` null opens the newest; an id past the newest 100 is read on its own. `only` narrows
 * it to the chats of one agent. */
async function view(asked: string | null, known: Known, only?: string): Promise<ScopedView> {
  const [{ items: listed, suggestions }, served, bots, remote, contexts] = await Promise.all([
    chatSessions(SESSION_LIMIT, only),
    harnessChoices().catch(() => null),
    botChoices(known.faces, only).catch(() => [] as ChatBotChoice[]),
    readRemote().then((found) => found.server?.name ?? null, () => null),
    pageContexts().catch(() => [] as PageContextChoice[]),
  ]);
  const harnesses = served ?? [];
  // The chat of one agent opens its Home, and never the session of another agent that an address names.
  const first = (only === undefined ? undefined : listed.find((item) => sessionOf(item).home)) ?? listed[0];
  const read = asked === null ? null : await chatSessionShow(asked);
  const mine = read !== null && (only === undefined || read.session.bot_id === only);
  const shown = mine ? read : first === undefined ? null : await chatSessionShow(first.id);
  const schedule = shown ? await scheduleOf(shown.session, known.triggers) : null;
  const sessions = listed.map((item) => sessionOf(item));
  for (const item of sessions) {
    known.owners.set(item.id, item.bot_id);
  }
  // `items` are the rows of the turns (reasoning, tool calls, messages to other agents, notices), each with its question.
  const active: ChatView["active"] = shown
    ? { session: sessionOf(shown.session, schedule), messages: shown.messages.map(messageOf), items: storedItems(shown.items) }
    : null;
  const own = active ? harnesses.find((harness) => harness.name === active.session.harness) : undefined;
  const sessionsShown = active && !sessions.some((item) => item.id === active.session.id) ? [active.session, ...sessions] : sessions;
  return {
    ...(read !== null && !mine ? { instead_of: asked } : {}),
    ...(served?.every((harness) => harness.missing !== undefined) ? { no_harness: true } : {}),
    sessions: sessionsShown,
    active,
    turn: shown && isWorking(shown.session) ? WORKING_TURN : IDLE_TURN,
    harness_ready: harnesses.length === 0 || own?.ready === true,
    harness: { name: active?.session.harness ?? harnesses.find((harness) => harness.ready)?.name ?? "", login_hint: own?.login_hint ?? null },
    bots,
    harnesses,
    page_contexts: contexts,
    server_name: remote,
    suggestions: [...(suggestions?.items ?? SUGGESTIONS)],
  };
}

/** What goes with a message: the harness, model and level picked, the page, and the files attached to the chat. */
export interface SendOptions {
  context_url?: string | null | undefined;
  harness?: string | undefined;
  model?: string | undefined;
  reasoning?: string | undefined;
  /** Names of files `chat files add` stored in the session, sent as `--file`. */
  files?: readonly string[] | undefined;
}

/** A file `chat files add` stored in a session. */
export interface AddedFile {
  name: string;
  kind: string;
  mime: string;
  bytes: number;
}

/** `chat files add SESSION --name NAME --base64 -`: the file's bytes in base64 on standard input. */
export async function addChatFile(sessionId: string, name: string, base64: string): Promise<AddedFile> {
  const data = await run<{ file: AddedFile }>(["chat", "files", "add", "--name", name, "--base64", "--", sessionId, "-"], base64);
  return data.file;
}

/** `chat send`, streamed: the text so far goes to `onDelta`, each row of the turn to `onItem`; Stop is `signal`. The harness and model picked for the chat go
 * as `--harness` and `--model` ("default" leaves the model to the harness), the level picked as `--reasoning`, the page as
 * `--context-url`, each attached file as `--file`. */
export function sendMessage(
  sessionId: string,
  text: string,
  onDelta: (text: string) => void,
  signal?: AbortSignal,
  options?: SendOptions,
  onItem?: (item: StoredItem) => void,
): Promise<SendResult> {
  const argv = [
    "chat",
    "send",
    ...opt("harness", options?.harness),
    ...opt("model", options?.model === "default" ? undefined : options?.model),
    ...opt("reasoning", options?.reasoning),
    ...opt("context-url", options?.context_url),
    ...(options?.files ?? []).flatMap((name) => ["--file", name]),
    "--",
    sessionId,
    text,
  ];
  return new Promise<SendResult>((resolve, reject) => {
    let soFar = "";
    let notices = 0;
    // How long a call took: the PC says it. For an older server, from the event that started it to the one that ended it.
    const started = new Map<string, number>();
    stream(argv, (event) => {
      if (event.event === "delta" && typeof event.text === "string") {
        soFar += event.text;
        onDelta(soFar);
        return;
      }
      const item = onItem ? itemOfEvent(event, notices + 1, new Date().toISOString()) : null;
      if (item) {
        notices += item.kind === "notice" && item.id.startsWith("notice-") ? 1 : 0;
        if (item.kind === "tool" && item.state === "running") {
          started.set(item.id, started.get(item.id) ?? performance.now());
        }
        const since = item.kind === "tool" && item.state !== "running" ? started.get(item.id) : undefined;
        onItem?.(since === undefined || item.ms !== undefined ? item : { ...item, ms: performance.now() - since });
      }
    }).then((handle) => {
      const stop = () => handle.cancel();
      signal?.addEventListener("abort", stop, { once: true });
      if (signal?.aborted) {
        stop();
      }
      handle.done.then((envelope) => {
        signal?.removeEventListener("abort", stop);
        const data = envelope.data as { message?: ChatMessage; usage?: unknown } | undefined;
        if (envelope.ok && data?.message) {
          resolve({ message: messageOf(data.message), usage: usageOf(data.usage) });
        } else {
          reject(asChatError(new CliApiError(envelope.error?.code ?? "ERROR", envelope.error?.message ?? "The harness stopped.", envelope.error?.details?.problems ?? [])));
        }
      }, (error: unknown) => reject(asChatError(error)));
    }, (error: unknown) => reject(asChatError(error)));
  });
}

const PICTURE_TYPES: readonly string[] = ["image/png", "image/jpeg", "image/gif", "image/webp"];

/** The pictures an answer names, for `RichText`: one that is missing, too large or no picture has failed, and so has every
 * one when the PC refuses. A lost connection is the caller's to try again. */
async function readPictures(sessionId: string, ids: readonly string[]): Promise<ReplyPicture[]> {
  const found = await chatPictures(sessionId, ids).catch((error: unknown) => {
    if (error instanceof CliApiError) {
      return [];
    }
    throw error;
  });
  return ids.map((id): ReplyPicture => {
    const picture = found.find((entry) => entry.id === id);
    const src = picture?.base64 && PICTURE_TYPES.includes(picture.mime ?? "") ? `data:${picture.mime};base64,${picture.base64}` : "";
    return { id, src, width: picture?.width || 16, height: picture?.height || 9, ...(src === "" ? { preview: "failed" as const } : {}) };
  });
}

/** The hits of `chat search` by chat: a chat is listed once, with the line of its newest matching message. */
export function hitsOf(found: readonly { session_id: string; session_title: string; content: string; created_at: string }[], owners: ReadonlyMap<string, string | null>): ChatSearchHit[] {
  const hits = new Map<string, ChatSearchHit>();
  for (const hit of found) {
    const known = hits.get(hit.session_id);
    if (!known || Date.parse(hit.created_at) > Date.parse(known.updated_at)) {
      hits.set(hit.session_id, {
        session_id: hit.session_id,
        title: hit.session_title,
        bot_id: owners.get(hit.session_id) ?? null,
        updated_at: hit.created_at,
        snippet: hit.content.replace(/\s+/g, " ").trim().slice(0, 160),
      });
    }
  }
  return [...hits.values()];
}

/** `bots edit --harness H`: the agent answers with it from now on. The model and the level it had were the old harness's. */
export async function useAsDefault(bot: string, harness: string, model: string): Promise<void> {
  await botEdit(bot, { harness, clearReasoning: true, ...(model === "default" ? { clearModel: true } : { model }) });
}

/** The Chat page's API: the design's, with the rows of a turn as it streams and Renew Home. */
export interface ChatPageApi extends ChatApi {
  send(
    sessionId: string,
    text: string,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
    options?: SendOptions,
    onItem?: (item: StoredItem) => void,
  ): Promise<SendResult>;
  /** `chat files add`: stores a file the person attached in the session. Left out, the composer offers no upload. */
  addFile?: ((sessionId: string, name: string, base64: string) => Promise<AddedFile>) | undefined;
  /** `chat pictures`: the pictures of a session that its answers name. Left out, each says "Picture not available". */
  pictures?: ((sessionId: string, ids: readonly string[]) => Promise<ReplyPicture[]>) | undefined;
  /** `chat sessions renew --bot B --if-home H`: the agent's new Home. Left out, the page offers no Renew Home. */
  renew?: ((bot: string, home: string) => Promise<ChatSession>) | undefined;
  /** "Use as the agent's default". Left out, the row of a switched harness offers no default. */
  useAsDefault?: ((bot: string, harness: string, model: string) => Promise<void>) | undefined;
}

/** The rows of a turn that another window sent, while it runs in the open chat. What the page has is known from its own
 * reads, so an event is sent for a new or a changed row and for a new message only. A read that fails is done again. */
class LiveTurn {
  private readonly listeners = new Set<(event: ChatEvent) => void>();
  private readonly mine = new Map<string, number>();
  private open: { session: string; working: boolean; rows: Map<string, string>; messages: Set<string> } | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;

  /** The page read a chat: the reads that are on their way are older than that, and are left out. */
  shown(found: ChatView): void {
    const { active, turn } = found;
    this.open = active && {
      session: active.session.id,
      working: turn.state === "streaming",
      rows: new Map((active.items ?? []).map((item) => [rowKey(item), JSON.stringify(item)])),
      messages: new Set(active.messages.map((message) => message.id)),
    };
    this.next();
  }

  /** This window sends a turn: its rows come with the stream. */
  async sending<T>(session: string, turn: Promise<T>): Promise<T> {
    this.mine.set(session, (this.mine.get(session) ?? 0) + 1);
    try {
      return await turn;
    } finally {
      this.mine.set(session, (this.mine.get(session) ?? 1) - 1);
    }
  }

  sends(session: string): boolean {
    return (this.mine.get(session) ?? 0) > 0;
  }

  subscribe(listener: (event: ChatEvent) => void): () => void {
    this.listeners.add(listener);
    this.next();
    return () => {
      this.listeners.delete(listener);
      this.next();
    };
  }

  private next(): void {
    clearTimeout(this.timer);
    if (this.open?.working && this.listeners.size > 0) {
      this.timer = setTimeout(() => void this.read(), LIVE_READ_MS);
    }
  }

  private async read(): Promise<void> {
    const open = this.open;
    if (!open) {
      return;
    }
    const found = this.sends(open.session) ? null : await chatSessionShow(open.session).catch(() => null);
    if (this.open !== open) {
      return;
    }
    if (found && !this.sends(open.session)) {
      this.tell(open, found);
    }
    this.next();
  }

  private tell(open: NonNullable<LiveTurn["open"]>, found: Awaited<ReturnType<typeof chatSessionShow>>): void {
    const session_id = open.session;
    const emit = (event: ChatEvent) => this.listeners.forEach((listener) => listener(event));
    for (const item of storedItems(found.items)) {
      const text = JSON.stringify(item);
      if (open.rows.get(rowKey(item)) !== text) {
        open.rows.set(rowKey(item), text);
        emit({ type: "item", session_id, item });
      }
    }
    for (const message of found.messages.filter((entry) => !open.messages.has(entry.id))) {
      open.messages.add(message.id);
      emit({ type: "message", session_id, message: messageOf(message) });
    }
    if (!isWorking(found.session)) {
      open.working = false;
      emit({ type: "turn", session_id, turn: IDLE_TURN });
    }
  }
}

/** The chats of the PC, or with `only` those of one agent. */
export function createChatApi(only?: string): ChatPageApi {
  const known = nothingKnown();
  const live = new LiveTurn();
  return {
    view: (sessionId, signal) =>
      guard(async () => {
        const found = await view(sessionId, known, only);
        const shown = found.active && live.sends(found.active.session.id) ? { ...found, turn: IDLE_TURN } : found;
        if (!signal?.aborted) {
          live.shown(shown);
        }
        return shown;
      }),
    search: (query) => guard(async () => hitsOf(await chatSearch(query), known.owners).filter((hit) => only === undefined || hit.bot_id === only)),
    harnesses: () => guard(harnessChoices),
    newSession: (input: NewChatInput) =>
      guard(async () => sessionOf(await chatSessionNew({ ...(input.bot_id ? { bot: input.bot_id } : {}), ...(input.harness ? { harness: input.harness } : {}) }))),
    rename: (id, title) => guard(async () => sessionOf(await chatSessionRename(id, title))),
    remove: (id) => guard(async () => ({ id: (await chatSessionDelete(id)).id, deleted: true as const })),
    send: (sessionId, ...rest) => live.sending(sessionId, sendMessage(sessionId, ...rest)),
    addFile: (sessionId, name, base64) => guard(() => addChatFile(sessionId, name, base64)),
    pictures: (sessionId, ids) => guard(() => readPictures(sessionId, ids)),
    renew: (bot, home) => guard(async () => sessionOf((await sessionRenew(bot, home)).home)),
    useAsDefault: (bot, harness, model) =>
      guard(() => useAsDefault(bot, harness, model)),
    subscribe: (onEvent) => live.subscribe(onEvent),
  };
}
