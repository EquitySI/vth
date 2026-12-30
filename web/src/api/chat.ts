/** The `vth` commands of the chat area: one function per command the UI uses. */
import { flag, opt, run } from "./cli";
import { type DoneHook, startJob } from "./jobs";
import type { ChatMessage, ChatModelsResult, ChatPicture, ChatSessionsResult, ChatReasoningResult, ChatSearchResult, ChatSendBody, ChatSession, HarnessInfo } from "./chat-types";

export * from "./chat-types";

// -- chat harnesses, sessions, search ---------------------------------------------------------

export const chatHarnessesList = async () =>
  (await run<{ items: HarnessInfo[] }>(["chat", "harnesses"])).items;

export const chatHarnessSet = (
  name: string,
  opts: {
    path?: string | null;
    model?: string | null;
    enabled?: boolean | null;
    extra_args?: string[] | null;
  },
) =>
  run<HarnessInfo>([
    "chat",
    "harnesses",
    "set",
    name,
    ...opt("path", opts.path),
    ...opt("model", opts.model),
    ...(opts.enabled === true ? ["--enable"] : opts.enabled === false ? ["--disable"] : []),
    ...(opts.extra_args ?? []).flatMap((a) => ["--arg", a]),
  ]);

export const chatModels = (harness: string, refresh = false) =>
  run<ChatModelsResult>(["chat", "models", harness, ...flag("refresh", refresh)]);

export const chatReasoning = (harness: string, model?: string, refresh = false) =>
  run<ChatReasoningResult>([
    "chat",
    "reasoning",
    harness,
    ...opt("model", model),
    ...flag("refresh", refresh),
  ]);

/** The sessions with what the PC suggests for an empty chat. */
export const chatSessions = (limit = 100, bot?: string) =>
  run<ChatSessionsResult>(["chat", "sessions", "list", ...opt("limit", limit), ...opt("bot", bot)]);

export const chatSessionsList = async (limit = 100, bot?: string) => (await chatSessions(limit, bot)).items;

export const chatSessionShow = (sessionId: string) =>
  run<{ session: ChatSession; messages: ChatMessage[]; items?: unknown }>(["chat", "sessions", "show", sessionId]);

export const chatSessionNew = (b?: {
  harness?: string;
  model?: string;
  reasoning?: string;
  title?: string;
  bot?: string;
}) =>
  run<ChatSession>([
    "chat",
    "sessions",
    "new",
    ...opt("bot", b?.bot),
    ...opt("harness", b?.harness),
    ...opt("model", b?.model),
    ...opt("reasoning", b?.reasoning),
    ...opt("title", b?.title),
  ]);

export const chatSessionRename = (sessionId: string, title: string) =>
  run<ChatSession>(["chat", "sessions", "rename", sessionId, title]);

export const chatSessionDelete = (sessionId: string) =>
  run<{ id: string; deleted: boolean }>(["chat", "sessions", "delete", sessionId]);

/** The most pictures one `chat pictures` serves. */
export const PICTURES_A_CALL = 20;

/** Of these pictures of a session, the ones the PC has ready, with their bytes: one list, then at most 20 in a call. */
export async function chatPictures(sessionId: string, ids: readonly string[]): Promise<ChatPicture[]> {
  const read = async (some: readonly string[]) => (await run<{ pictures: ChatPicture[] }>(["chat", "pictures", "--", sessionId, ...some])).pictures;
  const ready = new Set((await read([])).flatMap((picture) => (picture.state === "ready" ? [picture.id] : [])));
  const wanted = ids.filter((id) => ready.has(id));
  const found: ChatPicture[] = [];
  for (let at = 0; at < wanted.length; at += PICTURES_A_CALL) {
    found.push(...(await read(wanted.slice(at, at + PICTURES_A_CALL))));
  }
  return found;
}

export const chatSearch = async (query: string, limit = 50) =>
  (await run<{ query: string; items: ChatSearchResult[] }>(["chat", "search", query, ...opt("limit", limit)])).items;

/**
 * The Spec 30 send forms without an output flag: the gateway stream carries `delta` events anyway, and the
 * desktop app refuses `--ndjson` from the page. `--` comes before the positionals, so any text is sent as is.
 */
export function chatSendArgv(b: ChatSendBody): string[] {
  const isNew = Boolean(b.isNew || !b.sessionId);
  return [
    "chat",
    "send",
    ...(isNew ? ["--new"] : []),
    ...(isNew ? opt("bot", b.bot) : []),
    ...opt("harness", b.harness),
    ...opt("model", b.model),
    ...opt("reasoning", b.reasoning),
    "--",
    isNew ? "new" : (b.sessionId as string),
    b.prompt,
  ];
}

export const startChatSend = (b: ChatSendBody, onDone?: DoneHook) => {
  return startJob("chat", `Chat: ${b.prompt.slice(0, 30)}`, chatSendArgv(b), { onDone });
};
