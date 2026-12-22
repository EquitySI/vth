/** API client for `vth bots commands list` and `vth bots secrets list` (Spec 32, sections 7.8, 7.9 and 10.16).
 *
 * Both only read. A command is registered and a secret is stored on the person's own terminal; vth refuses both to the
 * web, so this file has no call for them. A secret's value is in no answer. */

import { run } from "./cli";

/** A program registered for one bot, with whether its pinned files still match. */
export interface BotCommandInfo {
  bot_id: string;
  name: string;
  program: string;
  args: string[];
  /** Null: the bot's own directory. */
  cwd: string | null;
  /** The pinned files: the program first, then what the person pinned with `--file`. */
  files: string[];
  timeout_seconds: number;
  env: string[];
  secret_env: string[];
  secret_out: string[];
  registered_at: string;
  state: "ok" | "changed";
  /** Why it is `changed`, in the PC's words; null when it is `ok`. */
  problem: string | null;
}

export interface BotCommandsList {
  bot_id: string;
  items: BotCommandInfo[];
  total: number;
}

export interface BotSecretsList {
  bot_id: string;
  names: string[];
  total: number;
}

/** `vth bots commands list <bot_id>` */
export async function botCommandsList(bot: string): Promise<BotCommandsList> {
  return run<BotCommandsList>(["bots", "commands", "list", "--", bot]);
}

/** `vth bots secrets list <bot_id>`: the names of the stored secrets, never a value. */
export async function botSecretsList(bot: string): Promise<BotSecretsList> {
  return run<BotSecretsList>(["bots", "secrets", "list", "--", bot]);
}
