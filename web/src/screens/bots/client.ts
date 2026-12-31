import {
  agentSet,
  botEdit,
  botSetEnabled,
  botShow,
  departmentsList,
  filesList,
  memoryList,
  memoryShow,
  memorySet,
} from "../../api/bots";
import type { BotInfo } from "../../api/bots-types";
import { ApiError as CliApiError } from "../../api/cli";
import { chatHarnessesList } from "../../api/chat";
import { profileShow, sessionsOfBot, skillsOfBot, soulSet } from "../../api/dock";
import type { DockSession } from "../../api/dock-types";
import { isReady } from "../../components/chat/harness";
import { apiError } from "../../design/contract/common";
import type {
  BotChanges,
  BotFilesView,
  BotListItem,
  BotProfile,
  BotSession,
  BotsApi,
  BotView,
  HarnessOption,
  MemoryText,
  ProfileFileName,
  SaveResult,
  SkillRow,
} from "../../design/contract/bots";

// The design's `BotsApi` over the commands of `api/bots.ts` and `api/dock.ts` (Spec 31 section 7, Spec 39 sections 5
// and 8). What the screens ask is what `vth bots` answers; nothing here is mock data. The PC pushes no events, so
// `subscribe` is never called: the screens read again on a timer instead (quietly, Spec 16 section 17.6).

/** The error of a call as the screens show it. The CLI's code stays, so a screen can tell `BOT_NOT_FOUND` apart. */
export function asScreenError(error: unknown): unknown {
  if (error instanceof CliApiError) {
    return apiError(error.kind, error.message, { problems: error.problems.map((message) => ({ field: "", message })), command: "bots" });
  }
  if (error instanceof Error && error.name === "ApiError") {
    return error;
  }
  return apiError("NETWORK", "Cannot reach the PC.", { retryable: true });
}

async function guard<T>(call: () => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asScreenError(error);
  }
}

/** The list item of a bot the command answered, with no conversation yet unless `latest` has one. */
export function itemOf(bot: BotInfo, latest: BotListItem["latest_session"] = null): BotListItem {
  return {
    id: bot.id,
    name: bot.name,
    description: bot.description,
    kind: bot.kind,
    enabled: bot.enabled,
    department: bot.department,
    is_head: bot.is_head,
    harness: { name: bot.harness.name, model: bot.harness.model },
    latest_session: latest,
  };
}

const sessionOf = (session: DockSession): BotSession => ({
  id: session.id,
  title: session.title,
  home: session.home,
  updated_at: session.updated_at,
  message_count: session.message_count,
  schedule_id: session.schedule_id,
});

/** The skills the bot sees (`bots profile show`), and the own skills that do not parse, which that command leaves out. */
export function skillRowsOf(profile: { skills: readonly { name: string; description: string; source: SkillRow["source"]; path: string }[] }, listed: readonly { name: string; description: string; source?: SkillRow["source"]; valid: boolean; problem: string | null }[]): SkillRow[] {
  const rows: SkillRow[] = profile.skills.map((skill) => ({ ...skill, valid: true, problem: null }));
  for (const skill of listed) {
    if (!skill.valid && !rows.some((row) => row.name === skill.name && row.source === (skill.source ?? "own"))) {
      const source = skill.source ?? "own";
      rows.push({ name: skill.name, description: skill.description, source, path: source === "own" ? `.agents/skills/${skill.name}/SKILL.md` : "", valid: false, problem: skill.problem });
    }
  }
  return rows;
}

const isConflict = (error: unknown): boolean => error instanceof CliApiError && error.kind === "BOT_CONFLICT";

/** The file's own command: `bots agent set`, `bots soul set` or `bots memory set MEMORY.md`, with `--if-match` unless the
 * person chose to overwrite. */
function writeFile(bot: string, file: ProfileFileName, text: string, ifMatch: string | undefined): Promise<unknown> {
  if (file === "AGENTS.md") {
    return agentSet(bot, text, ifMatch);
  }
  if (file === "SOUL.md") {
    return soulSet(bot, text, ifMatch);
  }
  return memorySet(bot, "MEMORY.md", text, ifMatch);
}

const FILE_ORDER: readonly ProfileFileName[] = ["AGENTS.md", "SOUL.md", "MEMORY.md"];

export function createBotsApi(): BotsApi {
  return {
    show: (id, signal) =>
      guard(async (): Promise<BotView> => {
        signal?.throwIfAborted();
        const [bot, departments, sessions, memory] = await Promise.all([botShow(id), departmentsList(), sessionsOfBot(id), memoryList(id)]);
        const department = departments.items.find((entry) => entry.id === bot.department);
        return {
          bot: {
            id: bot.id,
            name: bot.name,
            description: bot.description,
            kind: bot.kind,
            enabled: bot.enabled,
            department: bot.department,
            department_name: department?.name ?? null,
            is_head: bot.is_head,
            harness: { name: bot.harness.name, model: bot.harness.model, reasoning: bot.harness.reasoning },
            template: bot.template ?? null,
          },
          stats: {
            skills: bot.stats.skills,
            memory_files: bot.stats.memory_files,
            files: bot.stats.files,
            over_limit: bot.stats.over_limit,
            memory_bytes: bot.stats.memory_bytes,
          },
          sessions: sessions.map(sessionOf),
          memory: memory.items.map((file) => ({ name: file.file, bytes: file.bytes, updated_at: file.updated_at })),
        };
      }),

    profile: (id, signal) =>
      guard(async (): Promise<BotProfile> => {
        signal?.throwIfAborted();
        const [profile, listed] = await Promise.all([profileShow(id), skillsOfBot(id).catch(() => [])]);
        return { bot: profile.bot, template: profile.template, files: profile.files, skills: skillRowsOf(profile, listed) };
      }),

    memoryShow: (id, file, signal) =>
      guard(async (): Promise<MemoryText> => {
        signal?.throwIfAborted();
        const text = await memoryShow(id, file);
        return { file: text.file, text: text.text, bytes: text.bytes, sha256: text.sha256, updated_at: text.updated_at };
      }),

    files: (id, path, signal) =>
      guard(async (): Promise<BotFilesView> => {
        signal?.throwIfAborted();
        const view = await filesList(id, path === "" ? undefined : path);
        return { bot_id: view.bot_id, path, items: view.items, total_bytes: view.total_bytes, limit_bytes: view.limit_bytes };
      }),

    harnesses: () =>
      guard(async (): Promise<(HarnessOption & { display_name: string })[]> => (await chatHarnessesList()).map((harness) => ({ name: harness.name, display_name: harness.display_name || harness.name, ready: isReady(harness) }))),

    saveProfile: (id, changes: BotChanges) =>
      guard(async (): Promise<SaveResult> => {
        // `bots edit` sets a harness and has no option to clear it: refuse before anything is written.
        if (changes.general?.harness === null) {
          throw apiError("USAGE", "A bot's own harness cannot be cleared here. Pick another harness.", { command: "bots edit" });
        }
        const saved: string[] = [];
        const conflicts: ProfileFileName[] = [];
        // A file that changed on disk is flagged and never overwritten; the others of the same Save are still written.
        for (const file of FILE_ORDER) {
          const change = changes.files?.[file];
          if (change === undefined) {
            continue;
          }
          try {
            await writeFile(id, file, change.text, change.overwrite ? undefined : change.sha256);
            saved.push(file);
          } catch (error) {
            if (!isConflict(error)) {
              throw error;
            }
            conflicts.push(file);
          }
        }
        const general = changes.general;
        if (general !== undefined) {
          await botEdit(id, {
            ...(general.name !== undefined ? { name: general.name } : {}),
            ...(general.description !== undefined ? { description: general.description } : {}),
            ...(general.harness ? { harness: general.harness } : {}),
            ...(general.model === undefined ? {} : general.model === null ? { clearModel: true } : { model: general.model }),
            ...(general.reasoning === undefined ? {} : general.reasoning === null ? { clearReasoning: true } : { reasoning: general.reasoning }),
          });
          saved.push("General");
        }
        return { saved, conflicts };
      }),

    // The PC pushes no event: the screens read again on a timer.
    subscribe: () => () => undefined,
  };
}

/** `bots enable` and `bots disable`: the bot's page answers with its list item. */
export async function setEnabled(id: string, enabled: boolean): Promise<BotListItem> {
  try {
    return itemOf(await botSetEnabled(id, enabled));
  } catch (error) {
    throw asScreenError(error);
  }
}
