import { argv } from "../../api/argv";
import { RemoteError } from "../../api/errors";
import type { CliEvent, Transport } from "../../api/transport";
import type { AgentRow } from "../../design/contract/agents";
import type { NewChatDefaults } from "../../design/contract/appPrefs";
import type { SendResult } from "../../design/contract/chat";
import type { HarnessRow } from "../../design/contract/providers";
import { toErrorView } from "../shared/resource";
import { replyTo, type Reply } from "./chat";
import { harnessIn, levelIn, modelIn, type EngineChoice } from "./modelSheet";
import { streamSend } from "./send";

// What a new chat starts with, and how it starts. The agent: the one the address names, else the device's default, else the
// first that is on (`bots list` has the chief first). The harness and the model: the device's default, else the agent's own.
// The default counts as a whole: when its harness is not ready or has no such model, both are the agent's own.

export interface NewChatData {
  agents: readonly AgentRow[];
  harnesses: readonly HarnessRow[];
}

/** What a chat's address says (`/chat?…`), as the router gives it. */
export interface ChatAddress {
  session?: string | undefined;
  new?: string | undefined;
  /** Who answers a new chat. */
  agent?: string | undefined;
  /** Words for its message box: they wait for Send. */
  draft?: string | undefined;
  show?: string | undefined;
}

/** Whether an address of the chat asks for a new one: `?new=1`, or a draft or an agent with no chat named. */
export const isNewChat = (address: ChatAddress): boolean =>
  address.session === undefined && (address.new === "1" || address.draft !== undefined || address.agent !== undefined);

/** The address of a new chat, with words for its message box: they wait for Send. */
export const newChatAddress = (draft?: string): string => (draft ? `/chat?new=1&draft=${encodeURIComponent(draft)}` : "/chat?new=1");

export const SUGGESTIONS: readonly string[] = ["How did paper do overnight?", "Explain the drawdown of my last run", "What should I look at first today?"];

/** Null is a plain chat: no agent can answer. One that is off is passed over. */
export function agentToStart(agents: readonly AgentRow[], asked: string | null | undefined, preferred: string | null): AgentRow | null {
  const on = agents.filter((agent) => agent.enabled);
  const named = (id: string | null | undefined) => on.find((agent) => agent.id === id);
  return named(asked) ?? named(preferred) ?? on[0] ?? null;
}

const isReady = (harness: HarnessRow | null): harness is HarnessRow => harness?.state === "ready";

export function engineToStart(harnesses: readonly HarnessRow[], agent: AgentRow | null, defaults: Pick<NewChatDefaults, "harness" | "model">): EngineChoice {
  const chosen = defaults.harness === null ? null : harnessIn(harnesses, defaults.harness);
  // A harness whose models are not listed yet is taken at its word: the list says so when it comes.
  if (isReady(chosen) && (defaults.model === null || chosen.models.length === 0 || chosen.models.some((model) => model.id === defaults.model))) {
    return { harness: chosen.id, model: defaults.model, level: levelIn(modelIn(chosen, defaults.model), null) };
  }
  const own = agent?.harness.name ?? null;
  const harness = own === null ? (harnesses.find(isReady) ?? harnesses[0] ?? null) : harnessIn(harnesses, own);
  if (own === null || harness === null) {
    return { harness: harness?.id ?? own ?? "", model: null, level: levelIn(modelIn(harness, null), null) };
  }
  const model = agent?.harness.model ?? null;
  return { harness: own, model, level: agent?.reasoning ?? levelIn(modelIn(harness, model), null) };
}

export interface StartOptions {
  bot?: string;
  harness?: string;
  model?: string;
  reasoning?: string;
}

/** What the first message names. An agent that answers with what is its own is asked for by its name alone; for anything
 * else the whole choice is named, so the computer fills in nothing the screen did not show. */
export function startOptions(agent: AgentRow | null, engine: EngineChoice, own: EngineChoice): StartOptions {
  const bot = agent ? { bot: agent.id } : {};
  if (agent?.harness.name && engine.harness === own.harness && engine.model === own.model && engine.level === own.level) {
    return bot;
  }
  return { ...bot, ...(engine.harness ? { harness: engine.harness } : {}), ...(engine.model ? { model: engine.model } : {}), ...(engine.level ? { reasoning: engine.level } : {}) };
}

/** Why a chat did not start. `open`: the message may have reached the computer, and only its answer was lost. */
export class NotStarted extends Error {
  constructor(
    message: string,
    public open: boolean,
  ) {
    super(message);
    this.name = "NotStarted";
  }
}

/** The failures after which nobody knows whether the computer got the message. */
const OPEN_FAILURES: ReadonlySet<string> = new Set(["NETWORK", "TIMEOUT", "ABORTED", "SERVER", "BAD_RESPONSE"]);

function sessionIn(event: CliEvent): string | null {
  const named = (value: unknown) => (typeof value === "object" && value !== null && typeof (value as { id?: unknown }).id === "string" ? (value as { id: string }).id : null);
  return named(event.session) ?? named((event.data as { session?: unknown } | undefined)?.session);
}

/** Sends the first message of a chat that is not made yet: one call makes the chat and answers. Resolves with the reply that
 * is on its way as soon as the computer says which chat it made; rejects with `NotStarted` when it never did. */
export function startChat(transport: Transport, text: string, options: StartOptions): Promise<Reply> {
  if ([options.bot, options.harness, options.model, options.reasoning].some((value) => value?.startsWith("-"))) {
    // It would be read as another flag.
    return Promise.reject(new NotStarted("The computer sent a name this app cannot use.", false));
  }
  return new Promise<Reply>((resolve, reject) => {
    let answered = false;
    let lost: RemoteError | null = null;
    // The stream of every message, asked for a new chat: what follows the first event is the same.
    const listen = (onEvent: (event: CliEvent) => void) => (event: CliEvent) => {
      answered ||= event.event === "error";
      reply.session ||= sessionIn(event) ?? "";
      onEvent(event);
      if (reply.session) {
        resolve(reply);
      }
    };
    const making: Transport = {
      run: (args, runOptions) => transport.run(args, runOptions),
      stream: (_args, onEvent, runOptions) => {
        const handle = transport.stream(argv.chatSendNew(text, options), listen(onEvent), runOptions);
        handle.done.catch((error: unknown) => {
          lost = error instanceof RemoteError ? error : null;
        });
        return handle;
      },
      ...(transport.attach ? { attach: (call, after, onEvent, runOptions) => transport.attach!(call, after, listen(onEvent), runOptions) } : {}),
    };
    const reply = replyTo("", text, (onDelta, signal): Promise<SendResult> => streamSend(making)("", text, onDelta, signal));
    reply.result.catch((error: unknown) => {
      const open = !answered && lost !== null && OPEN_FAILURES.has(lost.kind);
      const why = !answered && lost !== null ? lost.message : toErrorView(error).message;
      reject(new NotStarted(open ? "It may have started. Look in Chats before you send it again." : why, open));
    });
  });
}
