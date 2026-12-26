import type { ChatBotChoice, ChatSession, ChatTurn, TurnUsage } from "../../design/contract/chat";
import { formatAgo, formatCount, formatDay } from "../shared/format";

// How a chat reads: who answers, what runs it, when a message was written, and what a turn took.

export const NBSP = " ";
const DOT = " · ";
const DAY_MS = 86_400_000;

/** "2 h ago" with no-break spaces, so a row never breaks inside it (the bot pages use it too). */
export function agoText(iso: string, now: Date): string {
  return formatAgo(iso, now).replaceAll(" ", NBSP);
}

/** Who answers a chat: the bot's name, or "Plain chat" for a chat without a bot. */
export function botName(bots: readonly ChatBotChoice[], id: string | null): string {
  if (id === null) {
    return "Plain chat";
  }
  return bots.find((bot) => bot.id === id)?.name ?? id;
}

/** The name an answer is signed with: the bot's, or the harness's for a plain chat (claude is Claude). */
export function authorName(bots: readonly ChatBotChoice[], session: Pick<ChatSession, "bot_id" | "harness">): string {
  if (session.bot_id !== null) {
    return botName(bots, session.bot_id);
  }
  return session.harness.slice(0, 1).toUpperCase() + session.harness.slice(1);
}

/** `claude · sonnet`; the model "default" is the harness's own, so it is not named. */
export function harnessText(session: Pick<ChatSession, "harness" | "model">): string {
  return session.model === "default" || session.model === "" ? session.harness : `${session.harness}${DOT}${session.model}`;
}

/** How long ago, as short as a row of a list needs it: "now", "12 min", "2 h", "3 d". */
export function shortAgo(iso: string, now: Date): string {
  const minutes = Math.round((now.getTime() - Date.parse(iso)) / 60_000);
  if (minutes < 1) {
    return "now";
  }
  if (minutes < 60) {
    return `${minutes}${NBSP}min`;
  }
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours}${NBSP}h` : `${Math.round(hours / 24)}${NBSP}d`;
}

/** 07:56 (UTC), the time under a message of a day that has its own separator. */
export function clockText(iso: string): string {
  return iso.slice(11, 16);
}

const dayNumber = (time: number): number => Math.floor(time / DAY_MS);

export function sameDay(a: string, b: string): boolean {
  return dayNumber(Date.parse(a)) === dayNumber(Date.parse(b));
}

/** The words of a day separator: Today, Yesterday, "Nov 28", and the year when it is not this one. */
export function dayLabel(iso: string, now: Date): string {
  const back = dayNumber(now.getTime()) - dayNumber(Date.parse(iso));
  if (back <= 0) {
    return "Today";
  }
  if (back === 1) {
    return "Yesterday";
  }
  const year = new Date(iso).getUTCFullYear();
  return year === now.getUTCFullYear() ? formatDay(iso) : `${formatDay(iso)} ${year}`;
}

/** What this window knows of a turn it streamed: the seconds it counted from `start` to `result`, and the usage. */
export interface TurnReceipt {
  seconds: number;
  usage: TurnUsage | null;
}

/** "12 s", "1 min 4 s". */
export function elapsedText(seconds: number): string {
  return seconds < 60 ? `${seconds}${NBSP}s` : `${Math.floor(seconds / 60)}${NBSP}min ${seconds % 60}${NBSP}s`;
}

/** "12 s · 1,204 tokens in, 86 out · $0.0049": a part the harness did not report is left out. */
export function receiptText({ seconds, usage }: TurnReceipt): string {
  const tokens = [
    usage?.input_tokens === undefined ? null : `${formatCount(usage.input_tokens)}${NBSP}tokens in`,
    usage?.output_tokens === undefined ? null : `${formatCount(usage.output_tokens)}${NBSP}out`,
  ].filter((part) => part !== null);
  const parts = [
    seconds < 1 ? `under 1${NBSP}s` : elapsedText(seconds),
    tokens.length > 0 ? tokens.join(", ") : null,
    usage?.total_cost_usd === undefined ? null : `$${usage.total_cost_usd.toFixed(4)}`,
  ];
  return parts.filter((part) => part !== null).join(DOT);
}

/** The line under the composer: the PC (not named while null), the harness and the model. */
export function footnoteText(serverName: string | null | undefined, engine: Pick<ChatSession, "harness" | "model">): string {
  const model = engine.model === "default" || engine.model === "" ? "default model" : engine.model;
  return [serverName, engine.harness, model].filter(Boolean).join(DOT);
}

export function limitText(length: number, limit: number): string {
  return `${formatCount(length)}${NBSP}/${NBSP}${formatCount(limit)} characters`;
}

/** The turn runs: the composer waits and Stop is offered. */
export function isRunning(turn: Pick<ChatTurn, "state">): boolean {
  return turn.state === "sending" || turn.state === "streaming";
}

/** "48 KB", "1.2 MB": the size of a file under its name. */
export function sizeText(bytes: number): string {
  if (bytes < 1_000) {
    return `${bytes}${NBSP}B`;
  }
  return bytes < 1_000_000 ? `${Math.round(bytes / 1_000)}${NBSP}KB` : `${(bytes / 1_000_000).toFixed(1)}${NBSP}MB`;
}

/** "320 ms", "1.9 s", "1 min 4 s": how long a tool call took. */
export function durationText(ms: number): string {
  if (ms < 1_000) {
    return `${ms}${NBSP}ms`;
  }
  return ms < 60_000 ? `${(ms / 1_000).toFixed(1)}${NBSP}s` : elapsedText(Math.round(ms / 1_000));
}

/** "1.4k tokens". */
export function tokensText(tokens: number): string {
  return tokens < 1_000 ? `${tokens}${NBSP}tokens` : `${(tokens / 1_000).toFixed(1)}k${NBSP}tokens`;
}

/** The words a failed turn stores as its reply: "The reply failed. Harness 'pi' error." or, with no sentence, "The reply
 * failed (CODE).". */
const FAILED_REPLY = /^The reply failed(?:\.\s+(\S[\s\S]*)|\.| \([A-Z0-9_]+\)\.?)$/;

export interface FailedReply {
  /** The sentence the PC stored; a code stays on the PC. */
  reason: string;
  /** What was asked, to send again; null when there is no question before it. */
  asked: string | null;
}

/** The failure a chat ends with, read from its stored last message, so opening the chat again shows it the way the turn
 * did; null when the chat does not end in one. */
export function failedReply(messages: readonly { role: "user" | "assistant"; content: string }[]): FailedReply | null {
  const last = messages[messages.length - 1];
  const found = last?.role === "assistant" ? FAILED_REPLY.exec(last.content.trim()) : null;
  if (!found) {
    return null;
  }
  const asked = [...messages].reverse().find((message) => message.role === "user")?.content ?? null;
  return { reason: found[1] ?? "The harness could not answer.", asked };
}

// ---- what the phone does not show of the PC ----

/** The short words that stand for what was taken out, in the language of the app. */
export interface CleanWords {
  path: string;
  command: string;
}

export const CLEAN_WORDS: CleanWords = { path: "a file on the PC", command: "a command on the PC" };

export interface Cleaned {
  text: string;
  /** Nothing but paths and commands was in it. */
  gone: boolean;
}

// Two letters no text uses mark what was taken out until the words go in.
const PATH_MARK = "\uE000";
const COMMAND_MARK = "\uE001";

/** A web address, which stays: with its scheme, or a name with a well-known ending. */
const WEB = String.raw`https?:\/\/[^\s"'\x60<>]+|(?<![\p{L}\p{N}_/.\\-])(?:[a-z0-9-]{1,63}\.){1,5}(?:com|org|net|io|dev|vn|gov|edu|info)(?:\/[^\s"'\x60<>]*)?`;
/** One name in a path. */
const NAME = String.raw`[\p{L}\p{N}_@+.~$-]`;
/** Where a path may begin: not inside a word, a fraction, an address or another path. */
const EDGE = String.raw`(?<![\p{L}\p{N}_/\\:.~%)-])`;
const REST = String.raw`[^\s"'\x60<>|;,()\[\]]*`;
/** A path in quotes may hold spaces. */
const ROOT = String.raw`(?:\/${NAME}+\/|~${NAME}{0,40}\/|\$\{?HOME\}?[/\\]|[A-Za-z]:[\\/]|\\\\${NAME}|file:\/\/)`;
/** Folders at the top of a disk: alone they are a path too; any other single word after a slash is a command of the chat. */
const TOPS = "bin|boot|data|dev|etc|home|lib|media|mnt|opt|private|proc|root|run|srv|sys|tmp|usr|var|Applications|Library|Users|Volumes";
const PATHS = new RegExp(
  [
    `(${WEB})`,
    String.raw`(["'\x60])(?:${ROOT})[^"'\x60\n]{0,1000}\2`,
    String.raw`file:\/\/${REST}`,
    String.raw`${EDGE}(?:%[A-Z_]{1,40}%|\$\{?HOME\}?|[A-Za-z]:(?=[\\/][^\s\\/]))[\\/]${REST}`,
    String.raw`${EDGE}\\\\${NAME}+\\${REST}`,
    String.raw`${EDGE}~${NAME}{0,40}\/${REST}`,
    String.raw`${EDGE}\.{1,2}\/(?=${NAME})${REST}`,
    String.raw`${EDGE}\.[\p{L}_]${NAME}{0,80}\/${REST}`,
    String.raw`${EDGE}\/(?:[\p{L}_.@]${NAME}*\/${REST}|(?:${TOPS})(?!${NAME}))`,
    // A folder and a file with an ending, or a file every project has.
    String.raw`(?<!${NAME}|[/\\:])(?:${NAME}{1,255}[/\\]){1,40}(?:${NAME}{0,255}\.(?:[a-z][a-z0-9]{0,9}|CSV|JSON|LOG|MD|PDF|PNG|PY|SQL|TXT)|Makefile|Dockerfile|LICENSE|README)(?!${NAME}|\/)(?::\d{1,9}){0,2}`,
  ].join("|"),
  "gu",
);

function withoutPaths(line: string): string {
  if (!/[/\\]/.test(line)) {
    return line;
  }
  return line.replace(PATHS, (found: string, web: string | undefined, quote: string | undefined) => {
    if (web !== undefined) {
      return found;
    }
    // The stop that ends the sentence, or the colon before a reason, is no part of the path.
    return quote !== undefined ? `${quote}${PATH_MARK}${quote}` : `${PATH_MARK}${/[.:!?]+$/.exec(found)?.[0] ?? ""}`;
  });
}

/** Programs whose name is no English word: with an option, or one of these words behind it, it is a command line. */
const PROGRAMS: ReadonlyMap<string, ReadonlySet<string>> = new Map(
  Object.entries({
    vth: "agents alerts alphas backtest bots chat config connectors data demo departments live optimize paper profiles remote runs schedules serve settings update version",
    git: "add apply branch checkout cherry-pick clone commit diff fetch init log merge pull push rebase reset restore show stash status switch tag worktree",
    npm: "ci exec i install publish run start test",
    npx: "",
    pnpm: "add dev exec install run test",
    yarn: "add build dev install run test",
    pip: "freeze install list show uninstall",
    pip3: "freeze install list show uninstall",
    uv: "add pip run sync venv",
    cargo: "add bench build check clean clippy fmt install run test",
    docker: "build compose exec images logs ps pull push run stop",
    kubectl: "apply delete describe exec get logs",
    systemctl: "daemon-reload restart start status stop",
    apt: "install remove update upgrade",
    brew: "install update upgrade",
    gh: "api issue pr repo run",
    maturin: "build develop",
    ...Object.fromEntries("apt-get awk bash chmod chown cmd cp curl df du grep java journalctl jq ls mkdir mv mypy node perl pkill powershell ps psql pwsh pytest python python3 rg rm rmdir rsync ruff rustup scp sed sh sqlite3 ssh sudo tar tee touch unzip wget xargs zsh".split(" ").map((name) => [name, ""])),
  }).map(([name, second]) => [name, new Set(second.split(" ").filter(Boolean))]),
);
/** Programs that are English words too: only with an option, and only at the start of a line. */
const WORDS = new Set("cat cd echo env export find go head kill less make more nohup open sleep sort tail time timeout touch watch which".split(" "));
const OPTION = /^--?[A-Za-z][\w-]*(?:=.*)?$/;
const PROMPT = /^\s{0,20}(?:\$ {1,4}(?=[A-Za-z_./~])|❯ ?|PS [A-Za-z]:[^>\n]{0,300}> ?|[A-Za-z]:\\[^>\n]{0,300}> ?|[\w.-]{1,64}@[\w.-]{1,64}[: ][^$#\n]{0,300}[$#](?: |$))/;
const OPERATOR = /^(?:&&|\|\|?|>>?|2>&1|2>.*)$/;

const bare = (word: string): string => word.replace(/^[("'`]+/, "");

/** `words[at]` starts a command line. */
function starts(words: readonly string[], at: number, lineStart: boolean): boolean {
  const name = bare(words[at] ?? "");
  const known = PROGRAMS.get(name);
  const next = words[at + 1] ?? "";
  if (known === undefined && !(lineStart && WORDS.has(name))) {
    return false;
  }
  if (known?.has(next.replace(/[.,;:!?)`"']+$/, ""))) {
    return true;
  }
  // An option or a pipe further on, in the same sentence.
  for (let look = at + 1; look < words.length && look <= at + 40; look += 1) {
    const word = words[look] ?? "";
    if (OPTION.test(word.replace(/[,;.:)`"']+$/, "")) || (known !== undefined && OPERATOR.test(word))) {
      return true;
    }
    if (/[.!?;:,)]$/.test(word)) {
      return false;
    }
  }
  return false;
}

/** The whole text is one command: a prompt, or a known program behind `sudo` and settings. */
function isCommand(text: string): boolean {
  if (PROMPT.test(text)) {
    return true;
  }
  const words = text.trim().replace(/^[%#>] /, "").split(/\s+/, 60);
  let at = 0;
  while (/^[A-Za-z_]\w*=/.test(words[at] ?? "")) {
    at += 1;
  }
  if (words[at] === "sudo" && words.length > at + 1) {
    return true;
  }
  return starts(words, at, true);
}

/** Commands inside a line: between backticks, or from the program's name to the end of the sentence. */
function withoutCommands(line: string): string {
  const quoted = line.replace(/`([^`\n]{1,1000})`/g, (found, inside: string) => (isCommand(inside) ? `\`${COMMAND_MARK}\`` : found));
  const words = quoted.split(" ");
  const kept: string[] = [];
  for (let at = 0; at < words.length; at += 1) {
    const word = words[at] ?? "";
    if (!PROGRAMS.has(bare(word)) || !starts(words, at, false)) {
      kept.push(word);
      continue;
    }
    while (at < words.length - 1 && !/[.!?;:,)]$/.test(words[at] ?? "")) {
      at += 1;
    }
    kept.push(`${/^[("'`]+/.exec(word)?.[0] ?? ""}${COMMAND_MARK}${/[.!?;:,)"'`]+$/.exec(words[at] ?? "")?.[0] ?? ""}`);
  }
  return kept.join(" ");
}

/** A text of a turn as the phone shows it: the paths and the command lines of the PC are taken out, and a short word
 * stands for each. It works on patterns, so a path written in a way it does not know stays. The question of the person
 * and the answer are the chat itself and do not come here. */
export function cleaned(text: string, words: CleanWords = CLEAN_WORDS): Cleaned {
  const lines: string[] = [];
  let goesOn = false; // the command goes on behind a backslash
  for (const line of text.replace(/[\uE000\uE001]/g, "").split("\n")) {
    if (goesOn || isCommand(line)) {
      goesOn = line.endsWith("\\");
      if (lines[lines.length - 1] !== COMMAND_MARK) {
        lines.push(COMMAND_MARK);
      }
    } else {
      lines.push(withoutPaths(withoutCommands(line)));
    }
  }
  const marked = lines.join("\n");
  return {
    text: marked.replaceAll(PATH_MARK, words.path).replaceAll(COMMAND_MARK, words.command),
    gone: !/[\p{L}\p{N}]/u.test(marked),
  };
}
