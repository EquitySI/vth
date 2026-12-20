import { type APIRequestContext, expect, test } from "@playwright/test";

/**
 * The schedules screens against a real backend (Spec 16 section 18.23, Spec 32 sections 12.2 and 14.4).
 *
 * The spec seeds its own department and bot through the gateway; the bot's id is made by `bots create` from its name
 * (D-130). The fake `claude` harness is set up by `make web-e2e SPECS="e2e/schedules.spec.ts"` on a temporary home: a
 * harness program can only be chosen on a person's own terminal, never through the gateway. In the browser it adds a
 * repeating schedule (no id typed), runs it now, opens the new session from the run, and finds the run on the runs
 * board (with the next fire time) and on the bot's page.
 */

const DEPARTMENT = "schedwork";
const BOT_NAME = "Schedule Bot";
const BOT = "schedule-bot";
const SCHEDULE_NAME = "Daily note";
const PROMPT = "Write the daily note.";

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
  await expect(page.getByText(`Run of ${SCHEDULE_NAME}`, { exact: false }).first()).toBeVisible();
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
