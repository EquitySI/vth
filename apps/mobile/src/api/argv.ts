/**
 * Argv builders for all Vector Trading Harness CLI commands sent by the mobile app.
 * Adheres strictly to Spec 30 Section 6.4:
 * - Positionals always after a '--' element
 * - Options use long names only, value as separate element
 * - Output flags: none for run; --ndjson for chat send streams
 */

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

  runsShow(id: string): string[] {
    return ["runs", "show", "--", id];
  },

  runsSeriesEquity(id: string, maxPoints = 400): string[] {
    return ["runs", "series", "--what", "equity", "--max-points", String(maxPoints), "--", id];
  },

  runsSeriesTrades(id: string, page = 1, pageSize = 50): string[] {
    return ["runs", "series", "--what", "trades", "--page", String(page), "--page-size", String(pageSize), "--", id];
  },

  runsSteps(id: string, page = 1, pageSize = 25): string[] {
    return ["runs", "steps", "--page", String(page), "--page-size", String(pageSize), "--", id];
  },

  runsCompare(id1: string, id2: string, maxPoints = 400): string[] {
    return ["runs", "compare", "--max-points", String(maxPoints), "--", id1, id2];
  },

  // Alphas
  alphasList(): string[] {
    return ["alphas", "list"];
  },

  alphasLibrary(): string[] {
    return ["alphas", "library"];
  },

  alphasShow(name: string): string[] {
    return ["alphas", "show", "--", name];
  },

  alphasSource(name: string): string[] {
    return ["alphas", "source", "--", name];
  },

  // Data
  dataList(): string[] {
    return ["data", "list"];
  },

  dataShow(id: string): string[] {
    return ["data", "show", "--", id];
  },

  dataPreview(id: string, limit = 50, symbol?: string): string[] {
    const args = ["data", "preview", "--limit", String(limit)];
    if (symbol) {
      args.push("--symbol", symbol);
    }
    args.push("--", id);
    return args;
  },

  dataStats(id: string): string[] {
    return ["data", "stats", "--", id];
  },

  // Paper
  paperStatus(): string[] {
    return ["paper", "status"];
  },

  paperTable(table: "equity" | "fills" | "decisions" | "events", limit = 50): string[] {
    return ["paper", "table", "--limit", String(limit), "--", table];
  },

  paperEquityTable(limit = 300): string[] {
    return ["paper", "table", "--limit", String(limit), "--", "equity"];
  },

  paperPause(): string[] {
    return ["paper", "pause"];
  },

  paperResume(): string[] {
    return ["paper", "resume"];
  },

  paperStop(flatten = false): string[] {
    return flatten ? ["paper", "stop", "--flatten"] : ["paper", "stop"];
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

  // Schedules (Spec 32 Section 11.2)
  schedulesList(botId: string): string[] {
    return ["bots", "schedules", "list", "--", botId];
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
  connectorsList(): string[] {
    return ["connectors", "list", "--json"];
  },

  connectorsShow(id: string): string[] {
    return ["connectors", "show", "--json", "--", id];
  },

  connectorsAccounts(): string[] {
    return ["connectors", "accounts", "--json"];
  },

  connectorsDoctor(key: string): string[] {
    return ["connectors", "doctor", "--json", "--", key];
  },

  connectorsAccount(key: string): string[] {
    return ["connectors", "account", "--json", "--", key];
  },

  connectorsInstruments(target: string, search?: string): string[] {
    const args = ["connectors", "instruments"];
    if (search) {
      args.push("--search", search);
    }
    args.push("--json", "--", target);
    return args;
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

  // Version
  version(): string[] {
    return ["version"];
  },
};
