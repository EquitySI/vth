/** The commands of the Bot Dock. Every call goes through `run` and `stream`, so the browser and the app share them. */
import { opt, run } from "./cli";
import type { DockSession, DockSessionDetail, SessionHarnessChange, SessionHome, SessionRenew } from "./dock-types";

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
