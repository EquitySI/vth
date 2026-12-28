import type { ChatBotChoice, PageContextChoice } from "../../design/contract/chat";
import type { SentFile } from "../../design/primitives";

// What the composer of Chat does with what the person does (UX11-39, design chat-composer): files attached within the
// PC's caps (Spec 29 section 6.4), the words that point at them ("Image #1"), the follow-ups queued while the agent
// answers, the `@` menu, and the context-usage ring. Pure: the composer keeps the state and does the uploads.

/** What the composer sends: without `text` the draft goes; a queued follow-up brings its own. The id of a file is the name
 * the PC stored it under. */
export interface OutgoingMessage {
  text?: string | undefined;
  files?: readonly SentFile[] | undefined;
  /** The run or dataset the follow-up was queued with. */
  ref?: PageContextChoice | null | undefined;
}

/** The PC's caps (Spec 29 section 6.4): files a message, and MiB a file. */
export const ATTACH_FILES = 10;
export const ATTACH_MIB = 10;
const MEBIBYTE = 1_048_576;

export type FileKind = "image" | "text" | "pdf" | "data";

export interface ComposerFile {
  id: string;
  /** The name the person's file has. */
  name: string;
  kind: FileKind;
  bytes: number;
  state: "uploading" | "ready" | "error";
  /** 0 to 1 while uploading: read, then sent to the PC. */
  progress: number;
  error: string | null;
  /** Trying again can help: the upload failed, not the file. */
  retryable: boolean;
  /** The name the PC stored it under, which `chat send --file` takes; null until it is stored. */
  stored: string | null;
}

/** What the browser says about a file the person pasted, dropped or picked. */
export interface FileFacts {
  name: string;
  size: number;
  type: string;
}

export const TOO_LARGE = `Too large (max ${ATTACH_MIB} MB)`;
export const NOT_SUPPORTED = "Type not supported";
export const TOO_MANY = `Too many files (max ${ATTACH_FILES})`;
export const UPLOAD_FAILED = "Upload failed";

// The extensions the PC takes, by the kind its bytes must prove (Spec 29 section 6.4).
const IMAGE = /\.(png|jpe?g|gif|webp)$/i;
const PDF = /\.pdf$/i;
const DATA = /\.(csv|tsv)$/i;
const TEXT = /\.(txt|log|md|py|ya?ml|toml|js|ts|tsx|sql|json)$/i;

/** The kind of a file by its name; null for a file the PC does not take (svg, bmp, xlsx, parquet, no extension). */
export function kindOfFile(name: string): FileKind | null {
  if (IMAGE.test(name)) {
    return "image";
  }
  if (PDF.test(name)) {
    return "pdf";
  }
  if (DATA.test(name)) {
    return "data";
  }
  return TEXT.test(name) ? "text" : null;
}

/** What to change when trying again cannot help. */
export function fixOf(error: string | null): string | null {
  if (error === TOO_LARGE) {
    return `Choose a file under ${ATTACH_MIB} MB`;
  }
  return error === NOT_SUPPORTED ? "Use an image, PDF, CSV or text file" : null;
}

/** "2.4 MB", "340 KB", "12 B". */
export function bytesText(bytes: number): string {
  if (bytes >= MEBIBYTE) {
    return `${Math.round((bytes / MEBIBYTE) * 10) / 10} MB`;
  }
  return bytes >= 1_024 ? `${Math.round(bytes / 1_024)} KB` : `${bytes} B`;
}

/** A name the PC takes: 2 to 128 letters, digits, spaces, `.`, `_` or `-`, starting and ending with a letter or digit,
 * no `..`. Anything else in the person's name becomes `_`; the extension is kept. */
export function storedName(name: string): string {
  const dot = name.lastIndexOf(".");
  const extension = dot > 0 ? name.slice(dot).toLowerCase().replace(/[^a-z0-9.]/g, "") : "";
  const stem = (dot > 0 ? name.slice(0, dot) : name)
    .replace(/[^A-Za-z0-9 ._-]/g, "_")
    .replace(/\.{2,}/g, ".")
    .replace(/^[^A-Za-z0-9]+/, "")
    .replace(/[^A-Za-z0-9]+$/, "")
    .slice(0, 128 - extension.length);
  return `${stem.length > 0 ? stem : "file"}${extension}`;
}

/** The next name to try when the PC has a file of that name with other bytes: `chart-2.png`, `chart-3.png`. */
export function nextName(name: string, attempt: number): string {
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name;
  const extension = dot > 0 ? name.slice(dot) : "";
  const suffix = `-${attempt}`;
  return `${stem.slice(0, 128 - extension.length - suffix.length)}${suffix}${extension}`;
}

/** Why the PC refused a file, in the tile's words, and whether trying again can help. */
export function refusalOf(code: string, message: string): { error: string; retryable: boolean } {
  if (code === "CHAT_FILE_TOO_LARGE") {
    return { error: TOO_LARGE, retryable: false };
  }
  if (code === "CHAT_FILE_TYPE" || code === "CHAT_FILE_NAME") {
    return { error: NOT_SUPPORTED, retryable: false };
  }
  if (code === "CHAT_FILE_LIMIT") {
    return { error: `This chat has ${ATTACH_FILES} files already`, retryable: false };
  }
  return { error: message || UPLOAD_FAILED, retryable: true };
}

// ---- the words of the draft that point at a file ----

const WORDS: Record<FileKind, string> = { image: "Image", text: "File", pdf: "File", data: "File" };

/** What the text says for a file: "Image #1". */
export function tokenOf(file: Pick<ComposerFile, "kind">, number: number): string {
  return `${WORDS[file.kind]} #${number}`;
}

/** The words of the draft drawn as chips: one per file that goes, and the agents that can be mentioned. */
export function chipsOf(files: readonly ComposerFile[], handles: readonly string[]): string[] {
  return [...files.flatMap((file, at) => (file.state === "error" ? [] : [tokenOf(file, at + 1)])), ...handles.map((handle) => `@${handle}`)];
}

function withToken(draft: string, token: string): string {
  const gap = draft === "" || /\s$/.test(draft) ? "" : " ";
  return `${draft}${gap}${token} `;
}

function counted(files: readonly ComposerFile[]): number {
  return files.filter((file) => file.state !== "error").length;
}

export interface Attached {
  files: ComposerFile[];
  draft: string;
  /** The ids of the files that start to upload, in the order they were given. */
  started: (string | null)[];
}

/** Files the person pasted, dropped or picked, checked against the caps: each is a tile in the state it earns, and one
 * that uploads puts its words in the draft. `ids` gives each file its id. */
export function addFiles(files: readonly ComposerFile[], draft: string, given: readonly FileFacts[], ids: () => string): Attached {
  let next = [...files];
  let text = draft;
  const started: (string | null)[] = [];
  for (const file of given) {
    const kind = kindOfFile(file.name);
    const error = kind === null ? NOT_SUPPORTED : file.size > ATTACH_MIB * MEBIBYTE ? TOO_LARGE : counted(next) >= ATTACH_FILES ? TOO_MANY : null;
    const entry: ComposerFile = {
      id: ids(),
      name: file.name,
      kind: kind ?? "text",
      bytes: file.size,
      state: error === null ? "uploading" : "error",
      progress: 0,
      error,
      retryable: false,
      stored: null,
    };
    next = [...next, entry];
    if (error === null) {
      text = withToken(text, tokenOf(entry, next.length));
    }
    started.push(error === null ? entry.id : null);
  }
  return { files: next, draft: text, started };
}

const TOKEN = /\b(Image|File) #(\d+)\b ?/g;

/** A file was taken away: its words leave the draft and the files after it count one less. */
export function removeFile(files: readonly ComposerFile[], draft: string, id: string): { files: ComposerFile[]; draft: string } {
  const at = files.findIndex((file) => file.id === id);
  const gone = files[at];
  if (!gone) {
    return { files: [...files], draft };
  }
  const number = at + 1;
  const text = draft.replace(TOKEN, (whole, word: string, digits: string) => {
    const value = Number(digits);
    if (value === number && word === WORDS[gone.kind]) {
      return "";
    }
    return value > number ? whole.replace(`#${digits}`, `#${value - 1}`) : whole;
  });
  return { files: files.filter((file) => file.id !== id), draft: text };
}

/** One file changed: its upload moved on, ended or failed. */
export function patchFile(files: readonly ComposerFile[], id: string, change: Partial<ComposerFile>): ComposerFile[] {
  return files.map((file) => (file.id === id ? { ...file, ...change } : file));
}

/** Retry: an upload that failed starts again, and its words come back into the draft. */
export function retryFile(files: readonly ComposerFile[], draft: string, id: string): { files: ComposerFile[]; draft: string; started: boolean } {
  const at = files.findIndex((file) => file.id === id);
  const file = files[at];
  if (!file || file.state !== "error" || !file.retryable) {
    return { files: [...files], draft, started: false };
  }
  const text = draft.includes(tokenOf(file, at + 1)) ? draft : withToken(draft, tokenOf(file, at + 1));
  return { files: patchFile(files, id, { state: "uploading", progress: 0, error: null, retryable: false }), draft: text, started: true };
}

/** The files that are stored, as the message shows them: the id is the name `chat send --file` takes. */
export function sentFiles(files: readonly ComposerFile[]): SentFile[] {
  return files.flatMap((file) => (file.state === "ready" && file.stored !== null ? [{ id: file.stored, name: file.name, kind: file.kind, size: bytesText(file.bytes) }] : []));
}

/** What the tile and the message say of a run or a dataset that goes along. */
export const refSize = (kind: PageContextChoice["kind"]): string => (kind === "run" ? "Run of this app" : "Dataset of this app");

export const refFile = (ref: PageContextChoice): SentFile => ({ id: ref.url, name: ref.label, kind: ref.kind, size: refSize(ref.kind) });

/** There is something to send: text, and no file still on its way. */
export function canSend(draft: string, files: readonly ComposerFile[]): boolean {
  return draft.trim() !== "" && !files.some((file) => file.state === "uploading");
}

// ---- the follow-ups that wait ----

export interface QueuedMessage {
  id: string;
  text: string;
  files: SentFile[];
  ref: PageContextChoice | null;
}

/** Why the follow-ups wait: Stop was pressed, or the turn failed; they go again with Send now or Resume. */
export type QueueHold = "stopped" | "failed" | null;

export function editQueued(queue: readonly QueuedMessage[], id: string, text: string): QueuedMessage[] {
  const words = text.trim();
  return words === "" ? [...queue] : queue.map((entry) => (entry.id === id ? { ...entry, text: words } : entry));
}

/** What happens to the follow-ups when the turn that ran ends: the first goes (or the one picked with Send now), or
 * they wait because the turn was stopped or failed. */
export function afterTurn(
  queue: readonly QueuedMessage[],
  ended: "done" | "failed" | "cancelled",
  hold: QueueHold,
  now: string | null,
): { send: QueuedMessage | null; queue: QueuedMessage[]; hold: QueueHold } {
  const picked = now === null ? null : (queue.find((entry) => entry.id === now) ?? null);
  if (picked) {
    return { send: picked, queue: queue.filter((entry) => entry.id !== picked.id), hold: null };
  }
  if (queue.length === 0) {
    return { send: null, queue: [], hold: null };
  }
  if (ended !== "done" || hold !== null) {
    return { send: null, queue: [...queue], hold: hold ?? (ended === "cancelled" ? "stopped" : "failed") };
  }
  const [first, ...rest] = queue;
  return { send: first ?? null, queue: rest, hold: null };
}

// ---- mentions ----

const TRAILING_MENTION = /(^|\s)@([\w-]*)$/;

/** The words after the `@` being typed at the end of the draft; null when no mention is being typed. */
export function mentionQuery(draft: string): string | null {
  const found = TRAILING_MENTION.exec(draft);
  return found ? (found[2] ?? "") : null;
}

export function insertMention(draft: string, handle: string): string {
  return draft.replace(TRAILING_MENTION, (_whole, before: string) => `${before}@${handle} `);
}

export function stripMention(draft: string): string {
  return draft.replace(TRAILING_MENTION, (_whole, before: string) => before);
}

export interface MentionOptions {
  agents: { id: string; label: string }[];
  refs: PageContextChoice[];
}

/** What the `@` menu offers for the words typed: the agents that are on, then the runs and datasets of this app. */
export function mentionOptions(query: string, bots: readonly ChatBotChoice[], refs: readonly PageContextChoice[]): MentionOptions {
  const words = query.trim().toLowerCase();
  const fits = (text: string) => words === "" || text.toLowerCase().includes(words);
  return {
    agents: bots.filter((bot) => bot.enabled && fits(`${bot.name} ${bot.id}`)).map((bot) => ({ id: bot.id, label: bot.name })),
    refs: refs.filter((entry) => fits(`${entry.label} ${entry.detail}`)),
  };
}

// ---- the context-usage ring ----

/** 54 500 as "54.5k", 400 000 as "400k", 1 200 000 as "1.2M". */
export function tokensShort(value: number): string {
  const trim = (number: number) => (Math.round(number * 10) / 10).toString();
  if (value >= 1_000_000) {
    return `${trim(value / 1_000_000)}M`;
  }
  return value >= 1_000 ? `${trim(value / 1_000)}k` : String(value);
}

/** How much of the model's window the chat used in its last turn, 0 to 1; null when the harness does not tell. */
export function usageOf(used: number | null, window: number | null): { value: number; text: string } | null {
  if (used === null || window === null || window <= 0 || used < 0) {
    return null;
  }
  return { value: Math.min(1, used / window), text: `${tokensShort(used)} of ${tokensShort(window)} tokens used` };
}
