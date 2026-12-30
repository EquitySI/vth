import { type APIRequestContext, expect, test } from "@playwright/test";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * The schedules screens against a real backend (Spec 16 section 18.23, Spec 32 sections 12.2 and 14.4).
 *
 * The spec seeds its own department and bot through the gateway; the bot's id is made by `bots create` from its name
 * (D-130). The fake `claude` harness is set up by `make web-e2e SPECS="e2e/schedules.spec.ts"` on a temporary home: a
 * harness program can only be chosen on a person's own terminal, never through the gateway. In the browser it adds a
 * repeating schedule (no id typed), runs it now, opens the new session from the run, and finds the run on the runs
 * board (with the next fire time) and on the bot's page.
 *
 * A second test makes a command schedule. Its command is a fake script the test writes to a temporary directory: it prints
 * lines, reaches no network and reads no key. A command is registered only on a person's own terminal, so the test
 * registers it through the service, as `scripts/web_e2e.py` does for the harness program.
 */

const DEPARTMENT = "schedwork";
const BOT_NAME = "Schedule Bot";
const BOT = "schedule-bot";
const SCHEDULE_NAME = "Daily note";
const PROMPT = "Write the daily note.";

const COMMAND = "fake-login";
const SHOTS = "test-results/schedules";
const COMMAND_SCHEDULE = "Fake login";
/** Fails with exit code 3 on every run after the first: a file beside it remembers that it ran. */
const FAKE_SCRIPT = `import pathlib, sys
mark = pathlib.Path(__file__).with_name("ran")
if mark.exists():
    print("the fake broker refused", file=sys.stderr)
    sys.exit(3)
mark.write_text("")
print("logged in to the fake broker")
`;
const REGISTER = `import sys
from datetime import UTC, datetime
from pathlib import Path
from vector_trading.services.bots.commands import CommandRegistry
home, bot, name, script = sys.argv[1:]
CommandRegistry(Path(home), lambda: datetime.now(UTC)).register(
    bot, name, program=sys.executable, args=[script], files=[script], timeout_seconds=30, replace=True)
`;

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const venvPython = join(root, ".venv", "bin", "python3");
const python = existsSync(venvPython) ? venvPython : "python3";
let scripts = "";

function register(home: string): void {
  const done = spawnSync(python, ["-c", REGISTER, home, BOT, COMMAND, join(scripts, "fake_login.py")], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root },
    encoding: "utf8",
  });
  expect(done.status, done.stderr).toBe(0);
}

async function call(
  request: APIRequestContext,
  argv: string[],
  stdin?: string
): Promise<{ ok: boolean; data?: Record<string, unknown>; error?: { code: string; message: string } }> {
  const response = await request.post("/api/v1/cli", {
    data: stdin === undefined ? { argv } : { argv, stdin },
  });
  expect(response.ok()).toBeTruthy();
  return response.json();
}

async function ok(
  request: APIRequestContext,
  argv: string[],
  stdin?: string
): Promise<Record<string, unknown>> {
  const envelope = await call(request, argv, stdin);
  expect(envelope.ok, JSON.stringify(envelope.error)).toBe(true);
  return envelope.data ?? {};
}

async function quietly(request: APIRequestContext, argv: string[]): Promise<void> {
  await call(request, argv).catch(() => undefined);
}

test.beforeAll(async ({ request }) => {
  await quietly(request, ["bots", "delete", BOT, "--purge"]);
  await quietly(request, ["departments", "delete", DEPARTMENT, "--force"]);
  const harnesses = await ok(request, ["chat", "harnesses", "--json"]);
  const items = harnesses.items as { name: string; status: string }[];
  expect(items.find((item) => item.name === "claude")?.status).toBe("ready");
  await ok(request, ["departments", "create", DEPARTMENT, "--name", "Schedule Work", "--json"]);
  const bot = await ok(request, [
    "bots",
    "create",
    "--name",
    BOT_NAME,
    "--department",
    DEPARTMENT,
    "--harness",
    "claude",
    "--json",
  ]);
  expect(bot.id).toBe(BOT);
});

test.afterAll(async ({ request }) => {
  if (scripts) rmSync(scripts, { recursive: true, force: true });
  await quietly(request, ["bots", "delete", BOT, "--purge"]);
  await quietly(request, ["departments", "delete", DEPARTMENT, "--force"]);
});

test("schedules: add a repeating schedule, run it now, open its session, see it on the board and on the bot page", async ({
  page,
}) => {
  // The Agent Dock stays closed: open at its 560 px beside a 1280 px window, it leaves the page the 640 px at which the
  // list hides the strip of latest runs that this test reads.
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.goto("/schedules");
  await expect(page.getByRole("heading", { name: "Schedules", level: 1 })).toBeVisible();

  // The form asks for no id, and offers Once, Every and Repeats, never an expression to type.
  await page.getByRole("button", { name: "New schedule" }).first().click();
  const form = page.getByRole("dialog", { name: "New schedule" });
  await expect(form).toBeVisible();
  await expect(form.getByLabel(/^id$/i)).toHaveCount(0);
  await expect(form.getByLabel(/cron/i)).toHaveCount(0);

  await form.getByRole("combobox", { name: "Agent" }).click();
  await page.getByRole("option", { name: BOT_NAME }).click();
  await form.getByLabel("Name").fill(SCHEDULE_NAME);
  await form.getByLabel("Task").fill(PROMPT);
  await form.getByRole("radio", { name: "Repeats" }).click();
  await form.getByRole("combobox", { name: "Repeats" }).click();
  await page.getByRole("option", { name: "Daily" }).click();
  await form.getByLabel("Time", { exact: true }).fill("09:00");
  await form.getByLabel("Time zone").fill("UTC");
  await expect(form.getByText("Next runs: Every day at 09:00 (UTC)")).toBeVisible();
  await form.getByRole("button", { name: "Create" }).click();
  await expect(form).toHaveCount(0);

  // Saving opens the new schedule: its words (the zone once), its next run and no run yet.
  await expect(page).toHaveURL(new RegExp(`/schedules\\?schedule=${BOT}:daily-note`));
  await expect(page.getByRole("heading", { name: SCHEDULE_NAME, level: 1 })).toBeVisible();
  await expect(page.getByText("Every day at 09:00 (UTC)", { exact: true })).toBeVisible();
  await expect(page.getByText("It has not run yet.")).toBeVisible();

  // Run now goes through the real runner and the fake harness; the run and its chat appear in the schedule's runs.
  await page.getByRole("button", { name: "Run now", exact: true }).first().click();
  const runs = page.getByRole("table", { name: "Runs" });
  await expect(runs.getByText("OK").first()).toBeVisible({ timeout: 30_000 });

  // The chat the run opened, with the line that says which schedule opened it.
  await page.getByRole("button", { name: /^Open chat/ }).first().click();
  await expect(page).toHaveURL(/\/chat\?session=s_/);
  await expect(page.getByText(`Opened by the schedule "${SCHEDULE_NAME}"`, { exact: false }).first()).toBeVisible();
  await expect(page.getByText("echo:", { exact: false }).first()).toBeVisible();

  // The list: the schedule in words with the strip of its latest runs. The strip is a column the table leaves out when it
  // has no room for it, so the window is wide and the Agent Dock closed here.
  await page.setViewportSize({ width: 1920, height: 1000 });
  await page.goto("/schedules");
  const dock = page.getByRole("button", { name: /^Agent Dock/ });
  if ((await dock.getAttribute("aria-pressed")) === "true") await dock.click();
  const row = page.getByRole("table", { name: "Schedules" }).locator("tr", { hasText: SCHEDULE_NAME });
  await expect(row).toContainText("Every day at 09:00 (UTC)");
  await expect(row.getByRole("switch", { name: `${SCHEDULE_NAME} is on` })).toBeVisible();
  await expect(row.getByText(/Latest runs, oldest first: OK/)).toBeVisible();

  // The runs board: the run, and the next fire time.
  await page.goto("/schedules/runs");
  await expect(page.getByRole("heading", { name: "Schedules", level: 1 })).toBeVisible();
  const board = page.getByRole("table", { name: "Runs" });
  await expect(board.getByText(SCHEDULE_NAME).first()).toBeVisible();
  await expect(board.getByText("OK").first()).toBeVisible();
  await expect(page.getByLabel("Runs on a timeline, 24 hours")).toBeVisible();
  await expect(page.locator('[data-state="upcoming"]').first()).toBeAttached();

  // The agent's page: its latest runs, under the table of its Schedules tab.
  await page.goto(`/agents/${BOT}`);
  await page.getByRole("tab", { name: /^Schedules/ }).click();
  const botRuns = page.getByTestId("bot-runs");
  await expect(botRuns.getByRole("table", { name: "Schedule runs" }).getByText(SCHEDULE_NAME)).toBeVisible();
});

test("schedules: add a command schedule with a fake command, run it, read its exit code and its log, see a changed script", async ({
  page,
  request,
}) => {
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  scripts = mkdtempSync(join(tmpdir(), "vth-fake-command-"));
  writeFileSync(join(scripts, "fake_login.py"), FAKE_SCRIPT);
  const home = String((await ok(request, ["config", "show", "--json"])).home);

  // With no command registered the form says what to type on a terminal, and Create stays off.
  await page.goto("/schedules");
  await page.getByRole("button", { name: "New schedule" }).first().click();
  const form = page.getByRole("dialog", { name: "New schedule" });
  await form.getByRole("radio", { name: "Command" }).click();
  await expect(form.getByLabel("Task")).toHaveCount(0);
  await form.getByRole("combobox", { name: "Agent" }).click();
  await page.getByRole("option", { name: BOT_NAME }).click();
  await expect(form.getByText(`No command is registered for ${BOT_NAME}`)).toBeVisible();
  await expect(form.getByText(new RegExp(`^vth bots commands add ${BOT} `))).toBeVisible();
  await form.getByLabel("Name").fill(COMMAND_SCHEDULE);
  await expect(form.getByRole("button", { name: "Create" })).toBeDisabled();

  register(home);
  await form.getByRole("button", { name: "Check again" }).click();
  await form.getByRole("combobox", { name: "Command" }).click();
  await page.getByRole("option", { name: COMMAND }).click();
  // Runs on: this main alone, for no worker is paired, and the line under it says so (FINAL-10).
  await expect(form.getByRole("combobox", { name: "Runs on" })).toBeVisible();
  await expect(form.getByText(/^Runs on .*this main\./)).toBeVisible();
  await form.getByLabel("Time zone").fill("UTC");
  await form.getByRole("button", { name: "Create" }).click();
  await expect(form).toHaveCount(0);

  // Its page: the command in place of the task, and its pinned files match.
  await expect(page.getByRole("heading", { name: COMMAND_SCHEDULE, level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Command", level: 2 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Task", level: 2 })).toHaveCount(0);
  await expect(page.getByText("Matches", { exact: true })).toBeVisible();

  // The first run ends with 0, and its log holds what the script printed.
  const run = page.getByRole("button", { name: "Run now", exact: true }).first();
  await run.click();
  const rows = page.getByRole("table", { name: "Runs" }).locator("tbody tr");
  await expect(rows).toHaveCount(1, { timeout: 30_000 });
  await expect(rows.first().getByText("OK", { exact: true })).toBeVisible();
  await expect(rows.first().getByText("0", { exact: true })).toBeVisible();
  // The node of the run stays in view beside the settings: the main, by its name.
  await expect(rows.first().getByTitle(/ \(main\)$/)).toBeVisible();
  await expect(rows.first().getByRole("button", { name: /^Open chat/ })).toHaveCount(0);
  await rows.first().getByRole("button", { name: /^Log of/ }).click();
  const viewer = page.getByRole("dialog", { name: `Log of ${COMMAND_SCHEDULE}` });
  await expect(viewer.getByRole("log")).toContainText("logged in to the fake broker");
  // It says when the run was due (a person started it) and where it ran: this main, by its name.
  const fact = (label: string) => viewer.locator("dt", { hasText: new RegExp(`^${label}$`) }).locator("xpath=following-sibling::dd[1]");
  await expect(fact("Due")).toHaveText("By hand");
  await expect(fact("Node")).toHaveText(((await rows.first().getByTitle(/ \(main\)$/).getAttribute("title")) ?? "").replace(/ \(main\)$/, ""));
  // The dialog alone: the page behind it shows paths of this machine.
  await viewer.screenshot({ path: `${SHOTS}/command-run-log.png` });
  await viewer.getByRole("button", { name: "Close" }).last().click();
  await expect(viewer).toHaveCount(0);

  // The second run fails with the script's own exit code.
  await run.click();
  await expect(rows).toHaveCount(2, { timeout: 30_000 });
  await expect(rows.first().getByText("Failed", { exact: true })).toBeVisible();
  await expect(rows.first().getByText("3", { exact: true })).toBeVisible();
  await rows.first().getByRole("button", { name: /^Log of/ }).click();
  await expect(viewer.getByRole("log")).toContainText("the fake broker refused");
  await viewer.getByRole("button", { name: "Close" }).last().click();

  // The runs board and the agent's page list the runs, which opened no chat, with the same exit code and log.
  await page.goto("/schedules/runs");
  const board = page.getByRole("table", { name: "Runs" }).locator("tr", { hasText: COMMAND_SCHEDULE });
  await expect(board).toHaveCount(2);
  await board.first().getByRole("button", { name: /^Log of/ }).click();
  await expect(viewer.getByRole("log")).toContainText("the fake broker refused");
  await page.goto(`/agents/${BOT}`);
  await page.getByRole("tab", { name: /^Schedules/ }).click();
  const latest = page.getByTestId("bot-runs").getByRole("table", { name: "Schedule runs" }).locator("tr", { hasText: COMMAND_SCHEDULE });
  await expect(latest).toHaveCount(2);
  await expect(latest.first().getByRole("button", { name: /^Log of/ })).toBeVisible();

  // The script changes after it was registered: the page says so with the line to type, and a run starts nothing.
  writeFileSync(join(scripts, "fake_login.py"), `${FAKE_SCRIPT}# changed\n`);
  await page.goto(`/schedules?schedule=${BOT}:fake-login`);
  await expect(page.getByText("The script changed", { exact: true })).toBeVisible();
  await expect(page.getByText(new RegExp(`^vth bots commands add ${BOT} ${COMMAND} .*--replace$`))).toBeVisible();
  await run.click();
  await expect(rows).toHaveCount(3, { timeout: 30_000 });
  await expect(rows.first().getByText("COMMAND_CHANGED", { exact: true })).toBeVisible();
  await expect(rows.first().getByRole("button", { name: /^Log of/ })).toHaveCount(0);
});
