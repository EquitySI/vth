import type { AvatarArt } from "./agents";
import type { IsoTime } from "./common";

// The chats of the paired computers as the phone and tablet app lists them (Spec 16 section 18.2): the Feed and the Chats list read this one
// list, so a bell, a count and a working mark agree on both.

/** working: a turn runs. waiting: it needs the person. failed: the last turn ended on an error. done: it ended well. */
export type ChatWork = "working" | "waiting" | "failed" | "done";

export interface ChatEntry {
  /** The session's id on its computer. */
  id: string;
  title: string;
  /** null: a plain chat, with the harness alone. */
  agent: { id: string; name: string; avatar: AvatarArt | null } | null;
  computer: { id: string; name: string };
  /** null: not known. The computer runs an older vth, or the chat had no turn since it keeps this. */
  state: ChatWork | null;
  /** What happens now, or what it asks, in words a person reads: never a command, a file path or an address
   * (`isPlainLine`). null when there are no words for it: the state's own word stands there. */
  line: string | null;
  /** When the state began or the last turn ended. */
  updated_at: IsoTime;
}

export interface ChatList {
  /** What waits first, then what works, then the newest. */
  items: ChatEntry[];
  /** Paired computers that did not answer: their chats are missing here. */
  silent: { id: string; name: string }[];
  /** False: the computer does not say what its chats do, so nothing here is called waiting or active. */
  states: boolean;
}

const COMMAND = /`|\$[({A-Z]|&&|\|\||\s\|\s|(^|\s)--?[a-z][\w-]*|(^|\s)(sudo|vth|npm|git|python3?|bash|curl|cd|cat|ls|grep|sed)\s/;
const PATH = /(^|\s)[~.]?\/\S|\w\/\w|\w:\\|\w\.(py|js|ts|sh|json|jsonl|ya?ml|csv|md|txt|toml|parquet|log)\b|:\/\//;

/** Whether a line reads as plain words: no command, flag, file path or address in it. A list asks before it draws one. */
export function isPlainLine(text: string): boolean {
  return text.trim() !== "" && !COMMAND.test(text) && !PATH.test(text);
}

const rank = (state: ChatWork | null): number => (state === "waiting" ? 0 : state === "working" ? 1 : 2);

/** The order of the list. */
export function byUrgency(a: ChatEntry, b: ChatEntry): number {
  return rank(a.state) - rank(b.state) || Date.parse(b.updated_at) - Date.parse(a.updated_at);
}
