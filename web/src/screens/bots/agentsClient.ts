import { botSetEnabled, botsList, departmentsList } from "../../api/bots";
import type { BotInfo } from "../../api/bots-types";
import { chatHarnessesList } from "../../api/chat";
import { opt, run } from "../../api/cli";
import { sessionRenew } from "../../api/dock";
import type { DockSession } from "../../api/dock-types";
import type { HarnessRow } from "../chat/providers";
import { asScreenError } from "./client";
import { agentsOf, pictureSrc, type AgentFace, type AgentsData, type AvatarRead, type TemplateRow } from "./agentsData";

// The Agents list over the PC (UX11-34): every call is one `vth` command, its refusal reaches the screen in the CLI's
// words. Nothing here is mock data. The picture of an agent is read with `bots avatar --read` only when it changed (its
// digest), and written as the base64 of a PNG on standard input (`bots avatar --file -`).

async function guard<T>(call: () => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asScreenError(error);
  }
}

/** The most sessions read to count each agent's. */
export const SESSIONS_READ = 1000;

/** The pictures read or being read, by their digest. */
const pictures = new Map<string, Promise<string>>();

/** The picture of agent `id` whose digest is `sha256`, as a data address: `bots avatar --read` runs once for each digest,
 * whoever asks (the Agents page, an agent's page, the chat, the left bar). A read that fails, or that gives another picture
 * because it changed meanwhile, is not kept: the next one who asks reads it again. */
export function pictureOf(id: string, sha256: string): Promise<string> {
  const known = pictures.get(sha256);
  if (known) {
    return known;
  }
  const read = run<AvatarRead>(["bots", "avatar", "--read", "--", id]).then((full) => {
    const src = pictureSrc(full);
    if (src === null || full.picture?.sha256 !== sha256) {
      throw new Error("The picture changed while it was read.");
    }
    return src;
  });
  pictures.set(sha256, read);
  read.catch(() => pictures.delete(sha256));
  return read;
}

/** The mark of one agent; its picture is read again only when its digest changed. A refusal leaves the generated mark. */
async function faceOf(id: string): Promise<AgentFace | null> {
  try {
    const read = await run<AvatarRead>(["bots", "avatar", "--", id]);
    return { style: read.style, tint: read.tint, custom: read.custom, src: read.picture ? await pictureOf(id, read.picture.sha256).catch(() => null) : null };
  } catch {
    return null;
  }
}

export async function facesOf(ids: readonly string[]): Promise<Map<string, AgentFace>> {
  const read = await Promise.all(ids.map(async (id) => [id, await faceOf(id)] as const));
  return new Map(read.filter((entry): entry is readonly [string, AgentFace] => entry[1] !== null));
}

export type AvatarChoice = { style: number; tint: number | null; custom: string | null } | { png: string };

export interface NewAgent {
  name: string;
  description: string;
  harness: string | null;
  /** The model's id as the harness takes it, or null for its default. */
  model: string | null;
  template: string | null;
}

export interface AgentsClient {
  list(signal?: AbortSignal): Promise<AgentsData>;
  templates(signal?: AbortSignal): Promise<TemplateRow[]>;
  harnesses(): Promise<HarnessRow[]>;
  /** `bots create`, no id: the command makes it from the name (D-130). */
  create(input: NewAgent): Promise<BotInfo>;
  /** `bots avatar`: a mark (`--style` with `--tint` or `--custom`) or a picture (`--file -`). */
  setAvatar(id: string, choice: AvatarChoice): Promise<AvatarRead>;
  setEnabled(id: string, on: boolean): Promise<BotInfo>;
  /** `chat sessions renew --bot`: the old Home is kept, a new one starts. */
  renewHome(id: string): Promise<unknown>;
}

export function avatarArgv(id: string, choice: AvatarChoice): { argv: string[]; stdin?: string } {
  if ("png" in choice) {
    return { argv: ["bots", "avatar", "--file", "-", "--", id], stdin: choice.png };
  }
  return { argv: ["bots", "avatar", "--style", String(choice.style), ...opt("tint", choice.tint), ...opt("custom", choice.custom), "--", id] };
}

export function createArgv(input: NewAgent): string[] {
  return [
    "bots",
    "create",
    ...opt("template", input.template),
    ...opt("name", input.name.trim()),
    ...opt("description", input.description.trim()),
    ...opt("harness", input.harness),
    ...opt("model", input.model),
  ];
}

/** The model id of a harness whose picker says `name` ("Sonnet 5.5"), or null for the harness's own default. */
export function modelIdOf(rows: readonly HarnessRow[], harness: string | null, name: string | null): string | null {
  if (harness === null || name === null || name === "") {
    return null;
  }
  const models = rows.find((row) => row.name === harness)?.models ?? [];
  return models.find((model) => model.name === name)?.id ?? null;
}

export const agentsClient: AgentsClient = {
  list: (signal) =>
    guard(async () => {
      signal?.throwIfAborted();
      const [bots, departments, sessions, templates] = await Promise.all([
        botsList(),
        departmentsList(),
        run<{ items: DockSession[] }>(["chat", "sessions", "list", "--limit", SESSIONS_READ]).then((answer) => answer.items ?? [], () => [] as DockSession[]),
        run<{ items: TemplateRow[] }>(["bots", "templates", "list"]).then((answer) => answer.items ?? [], () => [] as TemplateRow[]),
      ]);
      const faces = await facesOf(bots.items.map((bot) => bot.id));
      return agentsOf({ bots: bots.items, departments: departments.items, sessions, templates, faces });
    }),
  templates: (signal) =>
    guard(async () => {
      signal?.throwIfAborted();
      return (await run<{ items: TemplateRow[] }>(["bots", "templates", "list"])).items;
    }),
  harnesses: () => guard(() => chatHarnessesList() as Promise<HarnessRow[]>),
  create: (input) => guard(() => run<BotInfo>(createArgv(input))),
  setAvatar: (id, choice) =>
    guard(() => {
      const { argv, stdin } = avatarArgv(id, choice);
      return run<AvatarRead>(argv, stdin);
    }),
  setEnabled: (id, on) => guard(() => botSetEnabled(id, on)),
  renewHome: (id) => guard(() => sessionRenew(id)),
};
