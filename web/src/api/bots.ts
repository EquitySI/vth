/** API client for `vth bots` and `vth departments` commands (Spec 31, section 7 & 10.2). */

import { flag, opt, run } from "./cli";
import type {
  AgentSetResponse,
  AgentShowResponse,
  BotCreateInput,
  BotDeleteResponse,
  BotEditInput,
  BotInfo,
  BotMoveResponse,
  BotsAuditResponse,
  BotsListResponse,
  Department,
  DepartmentCreateInput,
  DepartmentDeleteResponse,
  DepartmentEditInput,
  DepartmentsListResponse,
  FileDeleteResponse,
  FileReadResponse,
  FilesListResponse,
  FileWriteResponse,
  MemoryAppendResponse,
  MemoryDeleteResponse,
  MemoryListResponse,
  MemorySetResponse,
  MemoryShowResponse,
  SkillDeleteResponse,
  SkillsListResponse,
  SkillSetResponse,
  SkillShowResponse,
} from "./bots-types";

export * from "./bots-types";

export const RESERVED_IDS: ReadonlySet<string> = new Set([
  "father",
  "all",
  "none",
  "new",
  "self",
  "default",
  "trash",
  "audit",
  "bots",
  "departments",
  "system",
  "admin",
  "root",
  "user",
  "unassigned",
  "con",
  "prn",
  "aux",
  "nul",
  "com1",
  "com2",
  "com3",
  "com4",
  "com5",
  "com6",
  "com7",
  "com8",
  "com9",
  "lpt1",
  "lpt2",
  "lpt3",
  "lpt4",
  "lpt5",
  "lpt6",
  "lpt7",
  "lpt8",
  "lpt9",
]);

/** Validates a bot or department id per Spec 31 section 2.2. */
export function validateBotId(id: string): string | null {
  if (!id) return "ID is required";
  if (!/^[a-z][a-z0-9-]{1,31}$/.test(id)) {
    return "ID must start with a lowercase letter and contain 2 to 32 lowercase letters, digits, or hyphens";
  }
  if (id.endsWith("-")) return "ID must not end with a hyphen";
  if (id.includes("--")) return "ID must not contain consecutive hyphens";
  if (RESERVED_IDS.has(id)) return `ID '${id}' is reserved`;
  return null;
}

export function validateDepartmentId(id: string): string | null {
  return validateBotId(id);
}

/** Default display name derived from id (e.g. "risk-desk" -> "Risk desk"). */
export function defaultName(id: string): string {
  if (!id) return "";
  const spaced = id.replace(/-/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

// ---------------------------------------------------------------------------
// Bots API
// ---------------------------------------------------------------------------

/** `vth bots list [--department D | --unassigned]` */
export async function botsList(filter?: { department?: string; unassigned?: boolean }): Promise<BotsListResponse> {
  const argv = [
    "bots",
    "list",
    ...opt("department", filter?.department),
    ...flag("unassigned", filter?.unassigned),
  ];
  return run<BotsListResponse>(argv);
}

/** `vth bots show <bot_id>` */
export async function botShow(id: string): Promise<BotInfo> {
  return run<BotInfo>(["bots", "show", "--", id]);
}

/** `vth bots create [<bot_id>] [...]`: without an id the command makes it from the name (D-130). */
export async function botCreate(input: BotCreateInput): Promise<BotInfo> {
  const argv = [
    "bots",
    "create",
    ...opt("name", input.name),
    ...opt("description", input.description),
    ...opt("department", input.department),
    ...opt("harness", input.harness),
    ...opt("model", input.model),
    ...opt("reasoning", input.reasoning),
    ...opt("platform-access", input.platformAccess),
    ...(input.args ?? []).flatMap((a) => ["--arg", a]),
    ...(input.id === undefined ? [] : ["--", input.id]),
  ];
  return run<BotInfo>(argv);
}

/** `vth bots edit <bot_id> [...]` */
export async function botEdit(id: string, input: BotEditInput): Promise<BotInfo> {
  const argv = [
    "bots",
    "edit",
    ...opt("name", input.name),
    ...opt("description", input.description),
    ...opt("harness", input.harness),
    ...(input.clearModel ? ["--clear-model"] : opt("model", input.model)),
    ...(input.clearReasoning ? ["--clear-reasoning"] : opt("reasoning", input.reasoning)),
    ...opt("platform-access", input.platformAccess),
    ...(input.clearArgs ? ["--clear-args"] : (input.args ?? []).flatMap((a) => ["--arg", a])),
    "--",
    id,
  ];
  return run<BotInfo>(argv);
}

/** `vth bots enable <bot_id>` / `vth bots disable <bot_id>` */
export async function botSetEnabled(id: string, enabled: boolean): Promise<BotInfo> {
  return run<BotInfo>(["bots", enabled ? "enable" : "disable", "--", id]);
}

/** `vth bots delete <bot_id> [--purge]` */
export async function botDelete(id: string, purge?: boolean): Promise<BotDeleteResponse> {
  const argv = ["bots", "delete", ...flag("purge", purge), "--", id];
  return run<BotDeleteResponse>(argv);
}

/** `vth bots move <bot_id> (--department D [--position N] | --unassigned)` */
export async function botMove(
  id: string,
  target: { department?: string; position?: number; unassigned?: boolean },
): Promise<BotMoveResponse> {
  const argv = [
    "bots",
    "move",
    ...opt("department", target.department),
    ...opt("position", target.position),
    ...flag("unassigned", target.unassigned),
    "--",
    id,
  ];
  return run<BotMoveResponse>(argv);
}

/** `vth bots agent show <bot_id>` */
export async function agentShow(botId: string): Promise<AgentShowResponse> {
  return run<AgentShowResponse>(["bots", "agent", "show", "--", botId]);
}

/** `vth bots agent set <bot_id> - [--if-match SHA]` */
export async function agentSet(botId: string, text: string, ifMatch?: string): Promise<AgentSetResponse> {
  const argv = ["bots", "agent", "set", ...opt("if-match", ifMatch), "--", botId, "-"];
  return run<AgentSetResponse>(argv, text);
}

/** `vth bots agent reset <bot_id>` */
export async function agentReset(botId: string): Promise<AgentSetResponse> {
  return run<AgentSetResponse>(["bots", "agent", "reset", "--", botId]);
}

/** `vth bots skills list <bot_id>` */
export async function skillsList(botId: string): Promise<SkillsListResponse> {
  return run<SkillsListResponse>(["bots", "skills", "list", "--", botId]);
}

/** `vth bots skills show <bot_id> <skill>` */
export async function skillShow(botId: string, skill: string): Promise<SkillShowResponse> {
  return run<SkillShowResponse>(["bots", "skills", "show", "--", botId, skill]);
}

/** `vth bots skills set <bot_id> <skill> - [--if-match SHA]` */
export async function skillSet(
  botId: string,
  skill: string,
  text: string,
  ifMatch?: string,
): Promise<SkillSetResponse> {
  const argv = ["bots", "skills", "set", ...opt("if-match", ifMatch), "--", botId, skill, "-"];
  return run<SkillSetResponse>(argv, text);
}

/** `vth bots skills delete <bot_id> <skill>` */
export async function skillDelete(botId: string, skill: string): Promise<SkillDeleteResponse> {
  return run<SkillDeleteResponse>(["bots", "skills", "delete", "--", botId, skill]);
}

/** `vth bots memory list <bot_id>` */
export async function memoryList(botId: string): Promise<MemoryListResponse> {
  return run<MemoryListResponse>(["bots", "memory", "list", "--", botId]);
}

/** `vth bots memory show <bot_id> [file]` */
export async function memoryShow(botId: string, file?: string): Promise<MemoryShowResponse> {
  const positionals = file ? [botId, file] : [botId];
  return run<MemoryShowResponse>(["bots", "memory", "show", "--", ...positionals]);
}

/** `vth bots memory set <bot_id> <file> - [--if-match SHA]` */
export async function memorySet(
  botId: string,
  file: string,
  text: string,
  ifMatch?: string,
): Promise<MemorySetResponse> {
  const argv = ["bots", "memory", "set", ...opt("if-match", ifMatch), "--", botId, file, "-"];
  return run<MemorySetResponse>(argv, text);
}

/** `vth bots memory append <bot_id> <text> [--file F]` */
export async function memoryAppend(botId: string, text: string, file?: string): Promise<MemoryAppendResponse> {
  const argv = ["bots", "memory", "append", ...opt("file", file), "--", botId, text];
  return run<MemoryAppendResponse>(argv);
}

/** `vth bots memory delete <bot_id> <file>` */
export async function memoryDelete(botId: string, file: string): Promise<MemoryDeleteResponse> {
  return run<MemoryDeleteResponse>(["bots", "memory", "delete", "--", botId, file]);
}

/** `vth bots files list <bot_id> [--path P]` */
export async function filesList(botId: string, path?: string): Promise<FilesListResponse> {
  const argv = ["bots", "files", "list", ...opt("path", path), "--", botId];
  return run<FilesListResponse>(argv);
}

/** `vth bots files read <bot_id> <path> [--base64]` */
export async function fileRead(botId: string, path: string, base64?: boolean): Promise<FileReadResponse> {
  const argv = ["bots", "files", "read", ...flag("base64", base64), "--", botId, path];
  return run<FileReadResponse>(argv);
}

/** `vth bots files write <bot_id> <path> - [--base64] [--if-match SHA]` */
export async function fileWrite(
  botId: string,
  path: string,
  content: string,
  options?: { base64?: boolean; ifMatch?: string },
): Promise<FileWriteResponse> {
  const argv = [
    "bots",
    "files",
    "write",
    ...flag("base64", options?.base64),
    ...opt("if-match", options?.ifMatch),
    "--",
    botId,
    path,
    "-",
  ];
  return run<FileWriteResponse>(argv, content);
}

/** `vth bots files delete <bot_id> <path> [--recursive]` */
export async function fileDelete(botId: string, path: string, recursive?: boolean): Promise<FileDeleteResponse> {
  const argv = ["bots", "files", "delete", ...flag("recursive", recursive), "--", botId, path];
  return run<FileDeleteResponse>(argv);
}

/** `vth bots audit [--limit N] [--actor A] [--target T]` */
export async function botsAudit(options?: {
  limit?: number;
  actor?: string;
  target?: string;
}): Promise<BotsAuditResponse> {
  const argv = [
    "bots",
    "audit",
    ...opt("limit", options?.limit),
    ...opt("actor", options?.actor),
    ...opt("target", options?.target),
  ];
  return run<BotsAuditResponse>(argv);
}

// ---------------------------------------------------------------------------
// Departments API
// ---------------------------------------------------------------------------

/** `vth departments list` */
export async function departmentsList(): Promise<DepartmentsListResponse> {
  return run<DepartmentsListResponse>(["departments", "list"]);
}

/** `vth departments show <department_id>` */
export async function departmentShow(id: string): Promise<Department> {
  return run<Department>(["departments", "show", "--", id]);
}

/** `vth departments create <department_id> [--name S] [--description S] [--position N]` */
export async function departmentCreate(input: DepartmentCreateInput): Promise<Department> {
  const argv = [
    "departments",
    "create",
    ...opt("name", input.name),
    ...opt("description", input.description),
    ...opt("position", input.position),
    "--",
    input.id,
  ];
  return run<Department>(argv);
}

/** `vth departments edit <department_id> [--name S] [--description S] [--head BOT | --clear-head] [--position N]` */
export async function departmentEdit(id: string, input: DepartmentEditInput): Promise<Department> {
  const argv = [
    "departments",
    "edit",
    ...opt("name", input.name),
    ...opt("description", input.description),
    ...(input.clearHead ? ["--clear-head"] : opt("head", input.head)),
    ...opt("position", input.position),
    "--",
    id,
  ];
  return run<Department>(argv);
}

/** `vth departments delete <department_id> [--move-to D | --force]` */
export async function departmentDelete(
  id: string,
  options?: { moveTo?: string; force?: boolean },
): Promise<DepartmentDeleteResponse> {
  const argv = [
    "departments",
    "delete",
    ...opt("move-to", options?.moveTo),
    ...flag("force", options?.force),
    "--",
    id,
  ];
  return run<DepartmentDeleteResponse>(argv);
}
