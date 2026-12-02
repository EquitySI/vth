/** The commands of the Bot Dock. Every call goes through `run` and `stream`, so the browser and the app share them. */
import { opt, run } from "./cli";
import type { BotInfo } from "./bots-types";
import type {
  BotFromTemplateInput,
  BotProfile,
  BotTemplateDetail,
  BotTemplateItem,
  DockSession,
  DockSessionDetail,
  DockSkillItem,
  SessionHarnessChange,
  SessionHome,
  SessionRenew,
  SharedSkillDetail,
  SharedSkillItem,
  SharedSkillSetResponse,
  SoulResponse,
} from "./dock-types";

export * from "./dock-types";

/** The Home session of a bot; the command creates it on the first request. */
export const sessionHome = (bot: string) => run<SessionHome>(["chat", "sessions", "home", "--bot", bot]);

/** Ends the Home session and starts a new one; `ifHome` makes it fail with BOT_CONFLICT when another tab renewed first. */
export const sessionRenew = (bot: string, ifHome?: string) =>
  run<SessionRenew>(["chat", "sessions", "renew", "--bot", bot, ...opt("if-home", ifHome)]);

/** Stores a harness, model or reasoning on a session; a new harness starts a new conversation. */
export const sessionHarness = (sessionId: string, change: { harness: string; model?: string; reasoning?: string }) =>
  run<SessionHarnessChange>([
    "chat",
    "sessions",
    "harness",
    sessionId,
    "--harness",
    change.harness,
    ...opt("model", change.model),
    ...opt("reasoning", change.reasoning),
  ]);

/** Every session, newest first; the nav takes the newest title of each bot from it. */
export const sessionsForBots = async (limit = 100) =>
  (await run<{ items: DockSession[] }>(["chat", "sessions", "list", "--limit", limit])).items;

/** The sessions of one bot, newest first. */
export const sessionsOfBot = async (bot: string, limit = 100) =>
  (await run<{ items: DockSession[] }>(["chat", "sessions", "list", "--bot", bot, "--limit", limit])).items;

export const sessionDetail = (sessionId: string) => run<DockSessionDetail>(["chat", "sessions", "show", sessionId]);

export const sessionNew = (bot: string) => run<DockSession>(["chat", "sessions", "new", "--bot", bot]);

/** The argv of one dock turn without context: the text goes after `--`, as typed. */
export const dockSendArgv = (sessionId: string, text: string): string[] => ["chat", "send", "--", sessionId, text];

/** Sends one turn of the dock through `useChatTurn`, which adds `--context-url` when a page URL is given. */
export const sendDockTurn = (
  send: (prompt: string, argv: string[], contextUrl?: string | null) => Promise<void>,
  sessionId: string,
  text: string,
  contextUrl?: string | null,
) => send(text, dockSendArgv(sessionId, text), contextUrl);

// ---------------------------------------------------------------------------
// Profile, soul, templates and shared skills (spec 39 sections 5 to 7)
// ---------------------------------------------------------------------------

/** `bots profile show`: the three files, the template and the skills of a bot in one call. */
export const profileShow = (bot: string) => run<BotProfile>(["bots", "profile", "show", "--", bot]);

export const soulShow = (bot: string) => run<SoulResponse>(["bots", "soul", "show", "--", bot]);

/** `--if-match` is the digest of the text that was loaded; a stale one is BOT_CONFLICT. */
export const soulSet = (bot: string, text: string, ifMatch?: string) =>
  run<SoulResponse>(["bots", "soul", "set", ...opt("if-match", ifMatch), "--", bot, "-"], text);

export const soulReset = (bot: string) => run<SoulResponse>(["bots", "soul", "reset", "--", bot]);

/** `bots skills list` with the `source` and `path` of every skill. */
export const skillsOfBot = async (bot: string) =>
  (await run<{ bot_id: string; items: DockSkillItem[] }>(["bots", "skills", "list", "--", bot])).items;

export const templatesList = async () =>
  (await run<{ items: BotTemplateItem[]; total: number }>(["bots", "templates", "list"])).items;

export const templatesShow = (tid: string) => run<BotTemplateDetail>(["bots", "templates", "show", "--", tid]);

/** The argv of `bots create <id> --template <tid> ...`; only the options that are given are sent. */
export const botFromTemplateArgv = (input: BotFromTemplateInput): string[] => [
  "bots",
  "create",
  input.id,
  "--template",
  input.template,
  ...opt("name", input.name),
  ...opt("description", input.description),
  ...opt("department", input.department),
  ...opt("harness", input.harness),
  ...opt("model", input.model),
  ...opt("reasoning", input.reasoning),
];

export const botCreateFromTemplate = (input: BotFromTemplateInput) => run<BotInfo>(botFromTemplateArgv(input));

/** The id a client proposes for a template: the template id, then `<tid>-2`, `<tid>-3` while the id is taken. */
export function proposeBotId(templateId: string, taken: ReadonlySet<string>): string {
  if (!taken.has(templateId)) return templateId;
  for (let n = 2; n < 1000; n++) {
    const id = `${templateId}-${n}`;
    if (!taken.has(id)) return id;
  }
  return templateId;
}

export const sharedSkillsList = async () =>
  (await run<{ items: SharedSkillItem[]; total: number }>(["bots", "shared-skills", "list"])).items;

export const sharedSkillShow = (skill: string) => run<SharedSkillDetail>(["bots", "shared-skills", "show", "--", skill]);

export const sharedSkillSet = (skill: string, text: string, ifMatch?: string) =>
  run<SharedSkillSetResponse>(["bots", "shared-skills", "set", ...opt("if-match", ifMatch), "--", skill, "-"], text);

export const sharedSkillDelete = (skill: string) =>
  run<{ name: string; deleted: boolean }>(["bots", "shared-skills", "delete", "--", skill]);

/** `chat sessions rename` and `delete`, for the Sessions tab. */
export const sessionRename = (sessionId: string, title: string) =>
  run<DockSession>(["chat", "sessions", "rename", "--", sessionId, title]);

export const sessionDelete = (sessionId: string) =>
  run<{ id: string; deleted: boolean }>(["chat", "sessions", "delete", "--", sessionId]);
