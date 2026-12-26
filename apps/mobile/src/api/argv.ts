/**
 * Argv builders for every CLI command the mobile app sends.
 * Adheres strictly to Spec 30 Section 6.4:
 * - Positionals always after a '--' element
 * - Options use long names only, value as separate element
 * - Output flags: none for run; --ndjson for chat send streams
 */

/** When a schedule runs, as `bots schedules preview` and `add` take it: one time, an interval, or a time of day. */
export type ScheduleWhen =
  | { at: string; tz: string }
  | { every: string }
  | { repeat: "daily" | "weekdays" | "weekly" | "monthly"; time: string; days?: string; "month-day"?: string; tz: string };

/** A value that follows an option: one that starts with a hyphen would be read as another option, so it never leaves. */
function optionValue(option: string, value: string): string {
  if (value.startsWith("-")) {
    throw new RangeError(`--${option} takes no value that starts with a hyphen`);
  }
  return value;
}

/** `{ name: "Scout" }` as `--name Scout`; what is not given is left out. */
function optionsOf(options: Record<string, string | undefined>): string[] {
  return Object.entries(options).flatMap(([option, value]) => (value === undefined ? [] : [`--${option}`, optionValue(option, value)]));
}

export const argv = {
  // Runs
  runsList(options?: {
    page?: number;
    pageSize?: number;
    alpha?: string;
    state?: string;
    kind?: string;
  }): string[] {
    const args = ["runs", "list"];
    if (options?.page !== undefined) {
      args.push("--page", String(options.page));
    }
    if (options?.pageSize !== undefined) {
      args.push("--page-size", String(options.pageSize));
    }
    if (options?.alpha) {
      args.push("--alpha", options.alpha);
    }
    if (options?.state) {
      args.push("--state", options.state);
    }
    if (options?.kind) {
      args.push("--kind", options.kind);
    }
    return args;
  },

  // Chat
  chatHarnessesList(): string[] {
    return ["chat", "harnesses", "list"];
  },

  chatModels(harness: string, refresh = false): string[] {
    return refresh
      ? ["chat", "models", "--refresh", "--", harness]
      : ["chat", "models", "--", harness];
  },

  chatReasoning(harness: string, model?: string): string[] {
    const args = ["chat", "reasoning"];
    if (model) {
      args.push("--model", model);
    }
    args.push("--", harness);
    return args;
  },

  chatSessionsList(limit = 100, bot?: string): string[] {
    const args = ["chat", "sessions", "list", "--limit", String(limit)];
    if (bot) {
      args.push("--bot", bot);
    }
    return args;
  },

  chatSearch(query: string, limit = 50): string[] {
    return ["chat", "search", "--limit", String(limit), "--", query];
  },

  /** A new session from the New chat sheet: with a bot, or a plain chat on a harness (Spec 30 section 6.10.9). */
  chatSessionsNew({ bot, harness }: { bot?: string; harness?: string }): string[] {
    if (bot) {
      return ["chat", "sessions", "new", "--bot", bot];
    }
    return harness ? ["chat", "sessions", "new", "--harness", harness] : ["chat", "sessions", "new"];
  },

  chatSessionsShow(id: string): string[] {
    return ["chat", "sessions", "show", "--", id];
  },

  chatSessionsRename(id: string, title: string): string[] {
    return ["chat", "sessions", "rename", "--", id, title];
  },

  chatSessionsDelete(id: string): string[] {
    return ["chat", "sessions", "delete", "--", id];
  },

  /** A new Home for an agent; `home` is the one it replaces, so a renewal that comes late changes nothing. */
  chatSessionsRenew(bot: string, home: string): string[] {
    return ["chat", "sessions", "renew", "--bot", bot, "--if-home", home];
  },

  chatSendNew(
    text: string,
    options?: { harness?: string; model?: string; reasoning?: string; bot?: string }
  ): string[] {
    const args = ["chat", "send", "--ndjson", "--new"];
    if (options?.bot) {
      args.push("--bot", options.bot);
    }
    if (options?.harness) {
      args.push("--harness", options.harness);
    }
    if (options?.model) {
      args.push("--model", options.model);
    }
    if (options?.reasoning) {
      args.push("--reasoning", options.reasoning);
    }
    args.push("--", "new", text);
    return args;
  },

  chatSendExisting(
    id: string,
    text: string,
    options?: { harness?: string; model?: string; reasoning?: string }
  ): string[] {
    const args = ["chat", "send", "--ndjson"];
    if (options?.harness) {
      args.push("--harness", options.harness);
    }
    if (options?.model) {
      args.push("--model", options.model);
    }
    if (options?.reasoning) {
      args.push("--reasoning", options.reasoning);
    }
    args.push("--", id, text);
    return args;
  },

  chatSendBotNew(id: string, text: string): string[] {
    return ["chat", "send", "--ndjson", "--new", "--bot", id, "--", "new", text];
  },

  // Bots & Departments (Spec 31 Sections 7 and 9.1 - 9.2)
  botsList(options?: { department?: string; unassigned?: boolean }): string[] {
    const args = ["bots", "list"];
    if (options?.department) {
      args.push("--department", options.department);
    } else if (options?.unassigned) {
      args.push("--unassigned");
    }
    return args;
  },

  botsShow(id: string): string[] {
    return ["bots", "show", "--", id];
  },

  departmentsList(): string[] {
    return ["departments", "list"];
  },

  botsMemoryList(id: string): string[] {
    return ["bots", "memory", "list", "--", id];
  },

  botsMemoryShow(id: string, file?: string): string[] {
    const args = ["bots", "memory", "show", "--", id];
    if (file) {
      args.push(file);
    }
    return args;
  },

  // Setting up an agent (Spec 30 Section 4.1, D-150). Every value of an option is checked by `optionValue` first.
  botsTemplatesList(): string[] {
    return ["bots", "templates", "list"];
  },

  botsCreate(agent: { name?: string; description?: string; harness?: string; model?: string; reasoning?: string; template?: string }): string[] {
    return ["bots", "create", ...optionsOf(agent)];
  },

  botsEdit(id: string, changes: { name?: string; description?: string; harness?: string; model?: string | null; reasoning?: string | null }): string[] {
    const { model, reasoning, ...words } = changes;
    return [
      "bots",
      "edit",
      ...optionsOf(words),
      ...(model === null ? ["--clear-model"] : optionsOf({ model })),
      ...(reasoning === null ? ["--clear-reasoning"] : optionsOf({ reasoning })),
      "--",
      id,
    ];
  },

  botsTurn(id: string, on: boolean): string[] {
    return ["bots", on ? "enable" : "disable", "--", id];
  },

  /** To the trash of the computer. `--purge` has no builder: the phone never deletes for good. */
  botsDelete(id: string): string[] {
    return ["bots", "delete", "--", id];
  },

  botsSkillsList(id: string): string[] {
    return ["bots", "skills", "list", "--", id];
  },

  botsSkillsShow(id: string, skill: string): string[] {
    return ["bots", "skills", "show", "--", id, skill];
  },

  botsSkillsTurn(id: string, skill: string, on: boolean): string[] {
    return ["bots", "skills", on ? "enable" : "disable", "--", id, skill];
  },

  botsSoulShow(id: string): string[] {
    return ["bots", "soul", "show", "--", id];
  },

  /** The new soul goes on the standard input; `read` is the digest of the version it was written from. */
  botsSoulSet(id: string, read: string): string[] {
    return ["bots", "soul", "set", ...optionsOf({ "if-match": read }), "--", id, "-"];
  },

  // Schedules (Spec 32 Section 11.2)
  /** The schedules of one agent, or without it of all of them. */
  schedulesList(botId?: string): string[] {
    return botId === undefined ? ["bots", "schedules", "list"] : ["bots", "schedules", "list", "--", botId];
  },

  schedulesPreview(when: ScheduleWhen, count: number): string[] {
    return ["bots", "schedules", "preview", ...optionsOf({ ...when, count: String(count) })];
  },

  /** The task goes on the standard input. */
  schedulesAdd(botId: string, name: string, when: ScheduleWhen, paused: boolean): string[] {
    return ["bots", "schedules", "add", ...optionsOf({ name, ...when }), ...(paused ? ["--paused"] : []), "--", botId, "-"];
  },

  /** Every schedule of the computer fires again. Pausing them all is the computer's. */
  schedulesResumeAll(): string[] {
    return ["bots", "schedules", "resume", "--all"];
  },

  /** The latest runs of every schedule of one bot, newest first (a bot's view; never the board, which is refused). */
  botScheduleRuns(botId: string, limit = 10): string[] {
    return ["bots", "schedules", "runs", "--limit", String(limit), "--", botId];
  },

  scheduleShow(botId: string, id: string): string[] {
    return ["bots", "schedules", "show", "--", botId, id];
  },

  scheduleRuns(botId: string, id: string): string[] {
    return ["bots", "schedules", "runs", "--limit", "20", "--", botId, id];
  },

  schedulePause(botId: string, id: string): string[] {
    return ["bots", "schedules", "pause", "--", botId, id];
  },

  scheduleResume(botId: string, id: string): string[] {
    return ["bots", "schedules", "resume", "--", botId, id];
  },

  scheduleRun(botId: string, id: string): string[] {
    return ["bots", "schedules", "run", "--ndjson", "--", botId, id];
  },

  schedulerStatus(): string[] {
    return ["bots", "schedules", "status"];
  },

  // Connectors: the read surface (Spec 33 D11) and one write, `connectorsHalt` (Spec 30 section
  // 13.2, D-111). No other write path gets a builder here: resume, enable, disable, add, auth,
  // remove, submit and cancel stay refused by the PC's scope and absent from the app.
  connectorsAccounts(): string[] {
    return ["connectors", "accounts", "--json"];
  },

  connectorsDoctor(key: string): string[] {
    return ["connectors", "doctor", "--json", "--", key];
  },

  connectorsAccount(key: string): string[] {
    return ["connectors", "account", "--json", "--", key];
  },

  connectorsOrders(key: string, openOnly = false): string[] {
    const args = ["connectors", "orders"];
    if (openOnly) {
      args.push("--open");
    }
    args.push("--json", "--", key);
    return args;
  },

  connectorsFills(key: string, since?: string | null): string[] {
    const args = ["connectors", "fills"];
    if (since) {
      args.push("--since", since);
    }
    args.push("--json", "--", key);
    return args;
  },

  /**
   * Stop one account: write its halt file on the PC, which refuses every submit until a person
   * resumes it there. The reason is "halted from <device name>", one line with no control
   * character; the answer is the change document (`vt.connectors.change.v1`).
   */
  connectorsHalt(key: string, deviceName: string): string[] {
    const name = deviceName.replace(/[\u0000-\u001F\u007F-\u009F]+/g, " ").trim();
    return [
      "connectors",
      "halt",
      "--reason",
      `halted from ${name || "an unnamed device"}`,
      "--",
      key,
    ];
  },

  /** Read-only drift of one account: the order audit and the paper state, no venue call. */
  liveDrift(key: string, thresholdBps?: number): string[] {
    const args = ["live", "drift"];
    if (thresholdBps !== undefined) {
      args.push("--threshold-bps", String(thresholdBps));
    }
    args.push("--json", "--", key);
    return args;
  },

  // Alerts (Spec 30 sections 14.7 and 14.8): the phone reads the PC's alerts and marks them read.
  // `alerts read` is the phone's one new write and changes nothing but `read_at`.
  alertsList(query: { unread: boolean; limit: number; before?: string | null }): string[] {
    const args = ["alerts", "list"];
    if (query.unread) {
      args.push("--unread");
    }
    args.push("--limit", String(query.limit));
    if (query.before) {
      args.push("--before", query.before);
    }
    return args;
  },

  /** One alert, or with `through` that alert and every older unread one. */
  alertsRead(id: string, through: boolean): string[] {
    return through ? ["alerts", "read", "--through", "--", id] : ["alerts", "read", "--", id];
  },

  // Activity (Spec 30 Section 14.10): the alerts and what the agents did, in one list.
  activityList(query: { unread?: boolean; limit: number; agent?: string }): string[] {
    return ["activity", "list", ...(query.unread ? ["--unread"] : []), ...optionsOf({ limit: String(query.limit), agent: query.agent })];
  },

  /** One of each kind at most; with `through` also every older unread one of the same kind. */
  activityRead(ids: readonly string[], through: boolean): string[] {
    return ["activity", "read", ...(through ? ["--through"] : []), "--", ...ids];
  },

  // Version
  version(): string[] {
    return ["version"];
  },
};
