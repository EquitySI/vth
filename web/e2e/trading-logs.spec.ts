import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Logs against a real server and the bundled `fake` connector (no network, no money): the account is added, halted with a reason
 * and resumed through the commands, and `/trading/logs` lists its halt and its resume with who did each (a command at the PC
 * is "You") and the reason. The screen reads only. Start it as the other specs do: `VT_HOME=$(mktemp -d) vth serve --port 8123`.
 * Screenshots go to `test-results/trading-logs/`.
 */

const SHOTS = "test-results/trading-logs";
const KEY = "fake:e2e-logs";
const REASON = "drift alert";

test.use({ viewport: { width: 1600, height: 900 } });

const remove = (request: Parameters<typeof cli>[0]) => cli(request, ["connectors", "remove", KEY, "--yes", "--json"]);

test.beforeAll(async ({ request }) => {
  await remove(request);
  const fields = JSON.stringify({ api_key: "fake-value", api_secret: "fake-value" });
  const added = await (
    await request.post("/api/v1/cli", { data: { argv: ["connectors", "add", "fake", "--account", "e2e-logs", "--env", "sandbox", "--fields-file", "-", "--json"], stdin: fields } })
  ).json();
  expect(added.ok).toBe(true);
  expect((await (await cli(request, ["connectors", "auth", KEY, "--json"])).json()).ok).toBe(true);
  const enabled = await (await cli(request, ["connectors", "enable", KEY, "--max-order-value=1000", "--caps-currency=USDT", "--json"])).json();
  expect(enabled.ok).toBe(true);
  // A halt with its reason, and the resume after it: both are in the account's trail with who did them.
  expect((await (await cli(request, ["connectors", "halt", KEY, `--reason=${REASON}`, "--json"])).json()).ok).toBe(true);
  expect((await (await cli(request, ["connectors", "resume", KEY, "--json"])).json()).ok).toBe(true);
});

test.afterAll(async ({ request }) => {
  await remove(request);
});

/** The rows of the trail: Time, Account, Kind, Who and What of each. */
const trail = async (page: Page) =>
  page
    .getByRole("region", { name: "Audit trail" })
    .getByRole("row")
    .evaluateAll((rows) => rows.slice(1).map((row) => [...(row as HTMLTableRowElement).cells].map((cell) => (cell.textContent ?? "").replace(/\s+/g, " ").trim())));

test("logs: a halt and a resume of an account, who did each, the reason, and the kind filter", async ({ page, request }) => {
  await page.goto("/trading/logs");
  await expect(page).toHaveTitle(/^Logs - Vector Trading$/);
  await expect(page.getByRole("heading", { level: 1, name: "Logs" })).toBeVisible();
  // Logs is a tab of Live (UX-08c): the section's views, not the left bar.
  await expect(page.getByRole("navigation", { name: "Live views" }).getByRole("link", { name: "Logs", exact: true })).toHaveAttribute("aria-current", "page");

  const halt = page.getByRole("row").filter({ hasText: KEY }).filter({ hasText: `Halted: ${REASON}` });
  const resume = page.getByRole("row").filter({ hasText: KEY }).filter({ hasText: "Resumed" });
  await expect(halt).toHaveCount(1);
  await expect(resume).toHaveCount(1);
  await expect(halt).toContainText("Halt");
  await expect(halt).toContainText("You");
  await expect(resume).toContainText("Resume");
  await expect(resume).toContainText("You");
  // The newest first: the resume is above the halt, and the time is in UTC.
  const all = await trail(page);
  const at = (kind: string) => all.findIndex((cells) => cells[1] === KEY && cells[2] === kind);
  expect(at("Resume")).toBeGreaterThanOrEqual(0);
  expect(at("Resume")).toBeLessThan(at("Halt"));
  expect(all.find((cells) => cells[1] === KEY && cells[2] === "Enabled")?.[3]).toBe("You");
  expect(all.find((cells) => cells[1] === KEY && cells[2] === "Sign-in")?.[3]).toBe("You");
  await page.screenshot({ path: `${SHOTS}/logs.png` });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: `${SHOTS}/logs-dark.png` });
  await page.emulateMedia({ colorScheme: "light" });

  // A row opens its details under it: the reason, and no file name or line number.
  await halt.getByRole("button").first().click();
  await expect(page.getByText("Reason", { exact: true })).toBeVisible();
  await expect(page.getByText(REASON, { exact: true })).toBeVisible();
  expect(await page.locator("body").innerText()).not.toMatch(/\.jsonl|\.events|\.orders/);
  await page.screenshot({ path: `${SHOTS}/logs-detail.png` });
  await halt.getByRole("button").first().click();

  // The kind filter is in the address, and shows only Halt.
  await page.getByRole("combobox", { name: "Kind" }).click();
  await page.getByRole("option", { name: "Halt" }).click();
  await expect(page).toHaveURL(/kind=halt/);
  await expect(resume).toHaveCount(0);
  await expect(halt).toHaveCount(1);
  const filtered = await trail(page);
  expect(filtered.length).toBeGreaterThan(0);
  expect(filtered.every((cells) => cells[2] === "Halt")).toBe(true);
  await page.screenshot({ path: `${SHOTS}/logs-halt.png` });

  // The screen only read: the account is as the commands left it (resumed).
  const shown = await (await cli(request, ["connectors", "accounts", "--json"])).json();
  expect(shown.data.accounts.find((a: { key: string }) => a.key === KEY).halted).toBe(false);
});
