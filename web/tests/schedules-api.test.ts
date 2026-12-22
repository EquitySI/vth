import { afterEach, describe, expect, it } from "vitest";
import {
  scheduleAdd,
  scheduleDelete,
  scheduleEdit,
  schedulePause,
  schedulePreview,
  schedulesBoard,
  scheduleResume,
  scheduleRun,
  scheduleRunLog,
  scheduleRuns,
  scheduleShow,
  schedulerConfig,
  schedulerStatus,
  schedulesList,
  schedulesPauseAll,
  schedulesResumeAll,
} from "../src/api/schedules";
import { botCommandsList, botSecretsList } from "../src/api/bot-commands";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";

import type { BotCommand } from "../src/design/contract/schedules";
import { changesOf, createSchedulesApi, problemOf } from "../src/screens/schedules/client";
import { exitOf, limitText, registerLine } from "../src/screens/schedules/format";
import { emptyForm, formProblems, inputOfForm, type ScheduleFormState } from "../src/screens/schedules/schedules";

const seen: { argv: string[]; stdin?: string }[] = [];
const streamed: { argv: string[]; events: CliEvent[] }[] = [];

function call(i: number): { argv: string[]; stdin?: string } {
  const entry = seen[i];
  if (!entry) throw new Error(`Missing call at index ${i}`);
  return entry;
}

function fakeTransport(): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream(argv, onEvent) {
      const events: CliEvent[] = [];
      streamed.push({ argv, events });
      const event = { event: "delta", text: "working" };
      events.push(event);
      onEvent(event);
      const done = Promise.resolve<Envelope>({ ok: true, schema: "vt.ok.v1", data: {} });
      return { cancel() {}, done };
    },
  };
}

afterEach(() => {
  seen.length = 0;
  streamed.length = 0;
  setTransport(null);
});

describe("schedules API wrapper", () => {
  it("lists schedules with optional filters and a bot positional after --", async () => {
    setTransport(fakeTransport());

    await schedulesList();
    expect(call(0).argv).toEqual(["bots", "schedules", "list"]);

    await schedulesList({ department: "research", status: "active" });
    expect(call(1).argv).toEqual([
      "bots",
      "schedules",
      "list",
      "--department",
      "research",
      "--status",
      "active",
    ]);

    await schedulesList({ bot: "analyst" });
    expect(call(2).argv).toEqual(["bots", "schedules", "list", "--", "analyst"]);
  });

  it("shows one schedule", async () => {
    setTransport(fakeTransport());

    await scheduleShow("analyst", "morning-report");

    expect(call(0).argv).toEqual([
      "bots",
      "schedules",
      "show",
      "--",
      "analyst",
      "morning-report",
    ]);
  });

  it("adds a schedule with every option in order and the prompt on stdin", async () => {
    setTransport(fakeTransport());

    await scheduleAdd({
      bot: "scout",
      id: "scan",
      prompt: "Scan the new runs.",
      name: "Scan",
      trigger: { cron: "0 9 * * 1-5", tz: "UTC" },
      harness: "claude",
      model: "sonnet",
      reasoning: "high",
      misfire: "skip",
      catchup: "6h",
      timeout: "30m",
      paused: true,
      dryRun: true,
    });

    expect(call(0).argv).toEqual([
      "bots",
      "schedules",
      "add",
      "--name",
      "Scan",
      "--cron",
      "0 9 * * 1-5",
      "--tz",
      "UTC",
      "--harness",
      "claude",
      "--model",
      "sonnet",
      "--reasoning",
      "high",
      "--misfire",
      "skip",
      "--catchup",
      "6h",
      "--timeout",
      "30m",
      "--paused",
      "--dry-run",
      "--",
      "scout",
      "scan",
      "-",
    ]);
    expect(call(0).stdin).toBe("Scan the new runs.");
  });

  it("adds once and interval schedules with the matching trigger option", async () => {
    setTransport(fakeTransport());

    await scheduleAdd({
      bot: "analyst",
      id: "one-shot",
      prompt: "One run.",
      trigger: { at: "2026-12-01 09:00", tz: "Asia/Ho_Chi_Minh" },
    });
    expect(call(0).argv).toEqual([
      "bots",
      "schedules",
      "add",
      "--at",
      "2026-12-01 09:00",
      "--tz",
      "Asia/Ho_Chi_Minh",
      "--",
      "analyst",
      "one-shot",
      "-",
    ]);
    expect(call(0).stdin).toBe("One run.");

    await scheduleAdd({
      bot: "analyst",
      id: "interval",
      prompt: "Every run.",
      trigger: { every: "30m" },
    });
    expect(call(1).argv).toEqual([
      "bots",
      "schedules",
      "add",
      "--every",
      "30m",
      "--",
      "analyst",
      "interval",
      "-",
    ]);
  });

  it("adds without an id: the command makes it from the name", async () => {
    setTransport(fakeTransport());

    await scheduleAdd({ bot: "analyst", prompt: "Report.", name: "Daily report", trigger: { every: "2h" } });

    expect(call(0).argv).toEqual(["bots", "schedules", "add", "--name", "Daily report", "--every", "2h", "--", "analyst", "-"]);
    expect(call(0).stdin).toBe("Report.");
  });

  it("builds the repeat form: --repeat weekly --time 09:00 --days mon,wed --tz", async () => {
    setTransport(fakeTransport());

    await scheduleAdd({
      bot: "analyst",
      prompt: "Report.",
      name: "Report",
      trigger: { repeat: "weekly", time: "09:00", days: "mon,wed", tz: "Asia/Ho_Chi_Minh" },
    });
    expect(call(0).argv).toEqual([
      "bots", "schedules", "add", "--name", "Report",
      "--repeat", "weekly", "--time", "09:00", "--days", "mon,wed", "--tz", "Asia/Ho_Chi_Minh",
      "--", "analyst", "-",
    ]);

    await scheduleAdd({ bot: "analyst", prompt: "Report.", name: "Bills", trigger: { repeat: "monthly", time: "08:00", monthDay: 15, tz: "UTC" } });
    expect(call(1).argv).toEqual([
      "bots", "schedules", "add", "--name", "Bills",
      "--repeat", "monthly", "--time", "08:00", "--month-day", "15", "--tz", "UTC",
      "--", "analyst", "-",
    ]);

    await scheduleEdit("analyst", "report", { trigger: { repeat: "weekdays", time: "07:30", tz: "UTC" } });
    expect(call(2).argv).toEqual([
      "bots", "schedules", "edit", "--repeat", "weekdays", "--time", "07:30", "--tz", "UTC", "--", "analyst", "report",
    ]);
  });

  it("previews a repeat trigger and reads the board with its range, bot and status", async () => {
    setTransport(fakeTransport());

    await schedulePreview({ repeat: "weekly", time: "09:00", days: "mon,wed", tz: "UTC" }, 3);
    expect(call(0).argv).toEqual([
      "bots", "schedules", "preview", "--repeat", "weekly", "--time", "09:00", "--days", "mon,wed", "--tz", "UTC", "--count", "3",
    ]);

    await schedulesBoard();
    expect(call(1).argv).toEqual(["bots", "schedules", "board", "--range", "24h"]);

    await schedulesBoard("7d", { bot: "analyst", status: "failed" });
    expect(call(2).argv).toEqual(["bots", "schedules", "board", "--range", "7d", "--bot", "analyst", "--status", "failed"]);
  });

  it("never sends --session", async () => {
    setTransport(fakeTransport());

    await scheduleAdd({ bot: "analyst", prompt: "p", name: "n", trigger: { every: "5m" } });
    await scheduleEdit("analyst", "n", { name: "m" });
    await scheduleRun("analyst", "n", () => {});
    await schedulesList({ bot: "analyst" });

    const argvs = [...seen.map((entry) => entry.argv), ...streamed.map((entry) => entry.argv)];
    expect(argvs.length).toBeGreaterThan(3);
    expect(argvs.flat().some((part) => part.includes("session"))).toBe(false);
  });

  it("edits a schedule with clear flags and the prompt on stdin", async () => {
    setTransport(fakeTransport());

    await scheduleEdit("analyst", "morning-report", {
      prompt: "A new prompt.",
      name: "Morning report",
      trigger: { at: "2026-12-01T02:00:00Z", tz: "UTC" },
      harness: "codex",
      model: "gpt",
      reasoning: "low",
      misfire: "run-once",
      catchup: "2h",
      timeout: "1h",
      clearHarness: true,
      clearModel: true,
      clearReasoning: true,
      dryRun: true,
    });

    expect(call(0).argv).toEqual([
      "bots",
      "schedules",
      "edit",
      "--name",
      "Morning report",
      "--at",
      "2026-12-01T02:00:00Z",
      "--tz",
      "UTC",
      "--harness",
      "codex",
      "--model",
      "gpt",
      "--reasoning",
      "low",
      "--misfire",
      "run-once",
      "--catchup",
      "2h",
      "--timeout",
      "1h",
      "--clear-harness",
      "--clear-model",
      "--clear-reasoning",
      "--dry-run",
      "--",
      "analyst",
      "morning-report",
      "-",
    ]);
    expect(call(0).stdin).toBe("A new prompt.");
  });

  it("edits without a prompt keeps the stdin marker off", async () => {
    setTransport(fakeTransport());

    await scheduleEdit("analyst", "morning-report", { trigger: { every: "2h" } });

    expect(call(0).argv).toEqual([
      "bots",
      "schedules",
      "edit",
      "--every",
      "2h",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(call(0).stdin).toBeUndefined();
  });

  it("pauses, resumes and deletes one schedule or all schedules", async () => {
    setTransport(fakeTransport());

    await schedulePause("analyst", "morning-report");
    await scheduleResume("analyst", "morning-report");
    await schedulesPauseAll();
    await schedulesResumeAll();
    await scheduleDelete("analyst", "morning-report");

    expect(call(0).argv).toEqual(["bots", "schedules", "pause", "--", "analyst", "morning-report"]);
    expect(call(1).argv).toEqual(["bots", "schedules", "resume", "--", "analyst", "morning-report"]);
    expect(call(2).argv).toEqual(["bots", "schedules", "pause", "--all"]);
    expect(call(3).argv).toEqual(["bots", "schedules", "resume", "--all"]);
    expect(call(4).argv).toEqual(["bots", "schedules", "delete", "--", "analyst", "morning-report"]);
  });

  it("runs a schedule as a stream and forwards events", async () => {
    setTransport(fakeTransport());
    const events: CliEvent[] = [];

    const handle = await scheduleRun("analyst", "morning-report", (e) => events.push(e));

    expect(streamed[0]!.argv).toEqual([
      "bots",
      "schedules",
      "run",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(events).toEqual([{ event: "delta", text: "working" }]);
    expect(handle.done).toBeInstanceOf(Promise);
  });

  it("lists runs with the default limit and optional filters", async () => {
    setTransport(fakeTransport());

    await scheduleRuns("scout");
    expect(call(0).argv).toEqual(["bots", "schedules", "runs", "--limit", "50", "--", "scout"]);

    await scheduleRuns("scout", "hourly-scan", { limit: 10, status: "failed" });
    expect(call(1).argv).toEqual([
      "bots",
      "schedules",
      "runs",
      "--limit",
      "10",
      "--status",
      "failed",
      "--",
      "scout",
      "hourly-scan",
    ]);
  });

  it("previews a trigger without positionals", async () => {
    setTransport(fakeTransport());

    await schedulePreview({ cron: "0 9 * * 1-5", tz: "UTC" });
    expect(call(0).argv).toEqual([
      "bots",
      "schedules",
      "preview",
      "--cron",
      "0 9 * * 1-5",
      "--tz",
      "UTC",
      "--count",
      "5",
    ]);

    await schedulePreview({ at: "2026-12-01 09:00", tz: "Asia/Ho_Chi_Minh" }, 3);
    expect(call(1).argv).toEqual([
      "bots",
      "schedules",
      "preview",
      "--at",
      "2026-12-01 09:00",
      "--tz",
      "Asia/Ho_Chi_Minh",
      "--count",
      "3",
    ]);
  });

  it("reads and changes the scheduler status and config", async () => {
    setTransport(fakeTransport());

    await schedulerStatus();
    await schedulerConfig();
    await schedulerConfig({ maxConcurrent: 3, timezone: "UTC" });

    expect(call(0).argv).toEqual(["bots", "schedules", "status"]);
    expect(call(1).argv).toEqual(["bots", "schedules", "config"]);
    expect(call(2).argv).toEqual([
      "bots",
      "schedules",
      "config",
      "--max-concurrent",
      "3",
      "--timezone",
      "UTC",
    ]);
  });
});

const LOGIN: BotCommand = {
  name: "login",
  program: "/usr/bin/python3",
  args: ["/srv/my scripts/login.py", "--sandbox"],
  cwd: null,
  files: ["/usr/bin/python3", "/srv/my scripts/login.py"],
  timeout_seconds: 120,
  env: ["BROKER_USER"],
  secret_env: [{ name: "API_KEY", set: true }],
  secret_out: [{ name: "TOKEN", set: false }],
  registered_at: "2026-12-21T05:00:00Z",
  state: "ok",
  problem: null,
};

describe("command schedules API", () => {
  it("adds one with --command, no prompt marker and nothing on standard input", async () => {
    setTransport(fakeTransport());
    await scheduleAdd({ bot: "ops", name: "Daily login", command: "login", trigger: { repeat: "daily", time: "08:30", tz: "UTC" } });
    expect(call(0)).toEqual({
      argv: ["bots", "schedules", "add", "--name", "Daily login", "--command", "login", "--repeat", "daily", "--time", "08:30", "--tz", "UTC", "--", "ops"],
      stdin: undefined,
    });
  });

  it("edits the command, reads a run's log, and lists commands and the names of secrets", async () => {
    setTransport(fakeTransport());
    await scheduleEdit("ops", "daily-login", { command: "other" });
    await scheduleRunLog("ops", "daily-login.1", 200);
    await botCommandsList("ops");
    await botSecretsList("ops");
    expect(seen.map((entry) => entry.argv)).toEqual([
      ["bots", "schedules", "edit", "--command", "other", "--", "ops", "daily-login"],
      ["bots", "schedules", "log", "--tail", "200", "--", "ops", "daily-login.1"],
      ["bots", "commands", "list", "--", "ops"],
      ["bots", "secrets", "list", "--", "ops"],
    ]);
  });

  it("reads the commands of a device that may not list the secrets, and says nothing of whether they are set", async () => {
    setTransport({
      ...fakeTransport(),
      async run(argv) {
        return argv[1] === "commands"
          ? { ok: true, schema: "vt.ok.v1", data: { bot_id: "ops", items: [{ ...LOGIN, bot_id: "ops", secret_env: ["API_KEY"], secret_out: [] }], total: 1 } }
          : { ok: false, schema: "vt.error.v1", error: { code: "FORBIDDEN_COMMAND", message: "not from this device" } };
      },
    });
    const [command] = await createSchedulesApi().commands("ops");
    expect(command?.secret_env).toEqual([{ name: "API_KEY", set: null }]);
    expect(problemOf("ops", "login", command ?? null)).toBeNull();
  });
});

describe("what stops a command schedule", () => {
  it("is a changed script, a secret that is not stored or a command that is gone, with the line to type", () => {
    expect(problemOf("ops", "login", LOGIN)).toBeNull();
    // A secret the command writes may be missing: its first run stores it.
    expect(problemOf("ops", "login", { ...LOGIN, secret_env: [{ name: "API_KEY", set: false }] })).toMatchObject({ code: "SECRET_MISSING", fix: "vth bots secrets set ops API_KEY" });
    expect(problemOf("ops", "login", { ...LOGIN, state: "changed", problem: "login.py changed" })).toMatchObject({ code: "COMMAND_CHANGED", message: "login.py changed" });
    expect(problemOf("ops", "login", null)).toMatchObject({ code: "COMMAND_NOT_FOUND", fix: null });
  });

  it("registers the command again with every option it had, quoted for a shell", () => {
    expect(registerLine("ops", LOGIN)).toBe(
      "vth bots commands add ops login --program /usr/bin/python3 '--arg=/srv/my scripts/login.py' --arg=--sandbox --file '/srv/my scripts/login.py' --timeout-seconds 120 --env BROKER_USER --secret-env API_KEY --secret-out TOKEN --replace",
    );
    expect(registerLine("ops", { ...LOGIN, args: ["it's; rm x"], files: ["/usr/bin/python3"] })).toContain(`'--arg=it'"'"'s; rm x'`);
  });

  it("words an exit and a time limit", () => {
    expect(exitOf({ kind: "command", status: "ok", exit_code: 0 })).toEqual({ label: "0", tone: "success" });
    expect(exitOf({ kind: "command", status: "failed", exit_code: 3 })).toEqual({ label: "3", tone: "danger" });
    expect(exitOf({ kind: "command", status: "timeout", exit_code: null })).toEqual({ label: "killed", tone: "danger" });
    expect(exitOf({ kind: "command", status: "failed", exit_code: null })).toBeNull();
    expect(exitOf({ kind: "agent", status: "ok", exit_code: null })).toBeNull();
    expect([90, 300, 7200].map(limitText)).toEqual(["90 s", "5 min", "2 h"]);
  });
});

describe("the form's rules for each kind", () => {
  const form = (change: Partial<ScheduleFormState>): ScheduleFormState => ({ ...emptyForm("ops", "UTC"), name: "Daily login", ...change });
  const loaded = (items: BotCommand[]) => ({ status: "ok" as const, items, message: "" });
  const fields = (change: Partial<ScheduleFormState>) => formProblems(form(change)).map((problem) => `${problem.field}: ${problem.message}`);

  it("asks an agent task for its prompt and never for a command", () => {
    expect(fields({})).toEqual(["prompt: Write what the agent should do."]);
    expect(fields({ prompt: "Go." })).toEqual([]);
  });

  it("asks a command schedule for a registered command that still matches, and never for a prompt", () => {
    const command = { scheduleKind: "command" as const };
    expect(fields({ ...command, commands: loaded([]) })).toEqual(["command: Register a command on your terminal first."]);
    expect(fields({ ...command, commands: loaded([LOGIN]) })).toEqual(["command: Pick the command it runs."]);
    expect(fields({ ...command, command: "gone", commands: loaded([LOGIN]) })).toEqual(["command: Pick the command it runs."]);
    expect(fields({ ...command, command: "login", commands: loaded([{ ...LOGIN, state: "changed" }]) })).toEqual(["command: Its script changed since it was registered: register it again first."]);
    expect(fields({ ...command, command: "login", commands: loaded([LOGIN]) })).toEqual([]);
  });

  it("sends neither the prompt nor the harness typed before the switch to Command, and only what an edit changed", () => {
    const input = inputOfForm(form({ scheduleKind: "command", command: "login", prompt: "Typed before.", harness: "claude" }))!;
    expect(input).toMatchObject({ scheduleKind: "command", command: "login", prompt: "", harness: null });
    expect(changesOf({ ...input, command: "other" }, input)).toEqual({ command: "other" });
    expect(inputOfForm(form({ command: "login", prompt: "Go." }))).toMatchObject({ scheduleKind: "agent", command: null, prompt: "Go." });
  });
});
