import { chmodSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { type APIRequestContext, expect, test } from "@playwright/test";

/**
 * The schedules page against a real backend (Spec 32 sections 12.5 and 14.4).
 *
 * The spec seeds its own department, bot and schedule through the gateway and a fake harness, so
 * it runs against a fresh temporary home: `vth serve --port 8123` with `VT_E2E_URL` pointing at
 * it. It lists the schedule, filters by department, pauses and resumes it, opens the detail pane,
 * runs it now and pauses and resumes every schedule.
 */

const DEPARTMENT = "schedwork";
const BOT = "schedbot";
const SCHEDULE = "daily";
const SCHEDULE_NAME = "Daily note";
const PROMPT = "Write the daily note.";

let harnessDir = "";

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

function writeFakeHarness(): string {
  harnessDir = mkdtempSync(join(tmpdir(), "vt-schedules-e2e-"));
  const path = join(harnessDir, "fake_claude.mjs");
  writeFileSync(
    path,
    `#!/usr/bin/env node
const args = process.argv.slice(1);
if (args.includes("--version")) {
  console.log("9.9.9 (web schedules e2e)");
  process.exit(0);
}
let prompt = "";
const index = args.indexOf("-p");
if (index >= 0 && index + 1 < args.length) prompt = args[index + 1];
console.log(JSON.stringify({ type: "system", subtype: "init", session_id: "conv-web-e2e" }));
console.log(JSON.stringify({ type: "stream_event", event: { type: "content_block_delta",
  delta: { type: "text_delta", text: prompt } } }));
console.log(JSON.stringify({ type: "result", subtype: "success", is_error: false,
  result: prompt, session_id: "conv-web-e2e" }));
`,
    "utf8"
  );
  chmodSync(path, 0o755);
  return path;
}

test.beforeAll(async ({ request }) => {
  await quietly(request, ["bots", "delete", BOT, "--purge"]);
  await quietly(request, ["departments", "delete", DEPARTMENT, "--force"]);
  const harness = writeFakeHarness();
  const configured = await ok(request, [
    "chat",
    "harnesses",
    "set",
    "claude",
    "--path",
    harness,
    "--json",
  ]);
  expect(configured.status).toBe("ready");
  await ok(request, ["departments", "create", DEPARTMENT, "--name", "Schedule Work", "--json"]);
  await ok(request, [
    "bots",
    "create",
    BOT,
    "--name",
    "Schedule Bot",
    "--department",
    DEPARTMENT,
    "--harness",
    "claude",
    "--json",
  ]);
  await ok(
    request,
    [
      "bots",
      "schedules",
      "add",
      "--name",
      SCHEDULE_NAME,
      "--every",
      "1h",
      "--json",
      "--",
      BOT,
      SCHEDULE,
      "-",
    ],
    PROMPT
  );
});

test.afterAll(async ({ request }) => {
  await quietly(request, ["bots", "delete", BOT, "--purge"]);
  await quietly(request, ["departments", "delete", DEPARTMENT, "--force"]);
  if (harnessDir) rmSync(harnessDir, { recursive: true, force: true });
});

test("schedules: list, filter, pause, resume, run now, pause and resume all", async ({
  page,
}) => {
  page.on("dialog", (dialog) => void dialog.accept());
  const row = page.getByTestId(`schedule-row-${BOT}-${SCHEDULE}`);

  await page.goto("/bots/schedules");
  await expect(page.getByRole("heading", { name: "Schedules" })).toBeVisible();
  await expect(page.getByTestId("schedules-page")).toBeVisible();
  await expect(row).toBeVisible();
  await expect(row).toContainText(SCHEDULE_NAME);
  await expect(row).toContainText("every 1h");
  await expect(row).toContainText("Active");

  // The department filter narrows the list to the seeded department and bot.
  await page.goto(`/bots/schedules?department=${DEPARTMENT}`);
  await expect(row).toBeVisible();
  await page.getByRole("combobox", { name: /^Bot/ }).selectOption(BOT);
  await expect(page).toHaveURL(new RegExp(`bot=${BOT}`));
  await expect(row).toBeVisible();

  // Pause and resume one schedule from its row menu (no confirmation).
  await page.getByRole("button", { name: `Actions for ${SCHEDULE_NAME}` }).click();
  await page.getByRole("menuitem", { name: "Pause" }).click();
  await expect(row).toContainText("Paused");
  await page.getByRole("button", { name: `Actions for ${SCHEDULE_NAME}` }).click();
  await page.getByRole("menuitem", { name: "Resume" }).click();
  await expect(row).toContainText("Active");

  // The detail pane shows the stored prompt and the next fire times.
  await row.getByText(SCHEDULE_NAME).click();
  const detail = page.getByRole("region", { name: `Schedule ${SCHEDULE}` });
  await expect(detail).toBeVisible();
  await expect(detail).toContainText(PROMPT);
  await expect(page.getByTestId("next-runs").locator("li").first()).toBeVisible();

  // Run now goes through the real scheduler runner and the fake harness.
  await page.getByRole("button", { name: `Actions for ${SCHEDULE_NAME}` }).click();
  await page.getByRole("menuitem", { name: "Run now" }).click();
  await expect(page.getByTestId("run-history")).toContainText("Ok", { timeout: 30_000 });
  await expect(row).toContainText("Ok");

  // Pause all stops every schedule and shows the banner; Resume all starts them again.
  await page.getByTestId("pause-all").click();
  await expect(page.getByTestId("scheduler-banner")).toContainText("All schedules are paused.");
  await expect(row).toContainText("All paused");
  await page.getByTestId("resume-all").click();
  await expect(page.getByTestId("scheduler-banner")).toHaveCount(0);
  await expect(row).toContainText("Active");

  // The settings dialog reads the scheduler status and the home settings.
  await page.getByRole("button", { name: "Settings" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId("scheduler-status")).toContainText("Scheduler: running in vth");
  await expect(dialog.getByLabel("Max concurrent runs")).toHaveValue("2");
  await expect(dialog.getByLabel("Default time zone")).toHaveValue("UTC");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
});
