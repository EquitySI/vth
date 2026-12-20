import { expect, test, type Locator, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Logs against a real server and the bundled `fake` connector (no network, no money): the account is added, halted with a reason
 * and resumed through the commands, and `/trading/logs` lists, in the list pattern, its halt and its resume with who did each (a command at the PC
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
    .getByRole("table", { name: "Audit trail" })
    .getByRole("row")
    .evaluateAll((rows) =>
      rows.slice(1).map((row) =>
        [...(row as HTMLTableRowElement).cells]
          .filter((cell) => !cell.hasAttribute("data-menu"))
          .map((cell) => (cell.textContent ?? "").replace(/\. Open the line of .*$/, "").replace(/\s+/g, " ").trim()),
      ),
    );

/** Who did a line, as its Audit line dialog says; the dialog is closed again. */
async function whoOf(page: Page, row: Locator): Promise<string> {
  await row.getByRole("button", { name: /^Open the line of / }).click();
  const dialog = page.getByRole("dialog", { name: "Audit line" });
  const who = (await dialog.locator("dt", { hasText: /^Who$/ }).locator("xpath=following-sibling::dd[1]").innerText()).trim();
  await dialog.getByRole("button", { name: "Close" }).last().click();
  await expect(dialog).toHaveCount(0);
  return who;
}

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
  await expect(resume).toContainText("Resume");
  // The newest first: the resume is above the halt, and the time is in UTC.
  const all = await trail(page);
  const at = (kind: string) => all.findIndex((cells) => cells[1] === KEY && cells[2] === kind);
  expect(at("Resume")).toBeGreaterThanOrEqual(0);
  expect(at("Resume")).toBeLessThan(at("Halt"));
  // Who did each: a command at the PC is "You". A narrow table leaves Who out, so it is read in the line's dialog.
  for (const what of [`Halted: ${REASON}`, "Resumed", "Live trading turned on", "Signed in to the venue"]) {
    expect(await whoOf(page, page.getByRole("row").filter({ hasText: KEY }).filter({ hasText: what }))).toBe("You");
  }
  await page.screenshot({ path: `${SHOTS}/logs.png` });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: `${SHOTS}/logs-dark.png` });
  await page.emulateMedia({ colorScheme: "light" });

  // A line opens in the Audit line dialog: the reason, and no audit file, file name or line number.
  await halt.getByRole("button", { name: /^Open the line of / }).click();
  const line = page.getByRole("dialog", { name: "Audit line" });
  await expect(line.getByText("Reason", { exact: true })).toBeVisible();
  await expect(line.getByText(REASON, { exact: true })).toBeVisible();
  await expect(line.getByText("Audit file")).toHaveCount(0);
  expect(await page.locator("body").innerText()).not.toMatch(/\.jsonl|\.events|\.orders/);
  await page.screenshot({ path: `${SHOTS}/logs-detail.png` });
  await line.getByRole("button", { name: "Close" }).last().click();
  await expect(line).toHaveCount(0);

  // The kind filter, in the toolbar's Filter menu, is in the address, and shows only Halt.
  await page.getByRole("toolbar", { name: "Filter the audit trail" }).getByRole("button", { name: /^Filter( \d+)?$/ }).click();
  await page.getByRole("group", { name: "Kind" }).getByRole("menuitemcheckbox", { name: /^Halt/ }).click();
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
