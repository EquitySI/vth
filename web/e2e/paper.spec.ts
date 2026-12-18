import { expect, test, type APIRequestContext } from "@playwright/test";
import { cli } from "./cli";

// Paper (S-17) on `vth serve` with a temporary home: `examples generate` makes the synthetic dataset and the demo alphas,
// and a short `paper start` of an example alpha replays it, so the screen shows a real session on synthetic data. The
// specs wait for the state with web-first assertions and never sleep.

const ALPHA = "demo_momentum";
const DATASET = "example_sim";
const PROFILE = "binance_perp";

test.describe.configure({ mode: "serial" });

const stored = async (request: APIRequestContext): Promise<string[]> =>
  ((await (await cli(request, ["data", "list"])).json()).data.items as { id: string }[]).map((item) => item.id);
const alphas = async (request: APIRequestContext): Promise<string[]> =>
  ((await (await cli(request, ["alphas", "list"])).json()).data.items as { name: string }[]).map((item) => item.name);

let before: { datasets: string[]; alphas: string[] } | null = null;

test.beforeAll(async ({ request }) => {
  test.setTimeout(600_000);
  // the sample panel the studio spec below reads
  await cli(request, ["data", "sample", "--bars", "240"]);
  before = { datasets: await stored(request), alphas: await alphas(request) };
  expect((await cli(request, ["examples", "generate"])).ok()).toBeTruthy();
  if (!(await stored(request)).includes(DATASET) || !(await alphas(request)).includes(ALPHA)) {
    // An earlier spec made the examples and removed them again, and the marker stays: run the steps again.
    const again = await (await cli(request, ["examples", "generate", "--force"])).json();
    expect(again.ok).toBe(true);
    expect(again.data.failed).toBe(0);
  }
  // The last weeks of the dataset only, so the replay is short; `--new-session` archives a state of an earlier spec.
  const started = await cli(request, [
    "paper", "start", "--alpha", ALPHA, "--feed", `dataset:${DATASET}`, "--profile", PROFILE,
    "--from", "2024-11-01", "--max-order-value", "100000", "--new-session",
  ]);
  expect((await started.json()).ok).toBe(true);
});

// The examples leave a dataset, bars and demo alphas that the other specs would find in the same home: they go when the file is done.
test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  if (before) {
    const kept = before;
    for (const id of (await stored(api)).filter((id) => !kept.datasets.includes(id))) await cli(api, ["data", "delete", id]);
    for (const name of (await alphas(api)).filter((name) => !kept.alphas.includes(name))) await cli(api, ["alphas", "delete", name]);
    await cli(api, ["ohlcv", "delete", "--sources", "synthetic", "--markets", "factor-sim"]);
  }
  await api.dispose();
});

const stateOf = async (request: APIRequestContext) => (await (await cli(request, ["paper", "status"])).json()).data.control_state as string;

test("paper: /paper shows the running session with its account, its metrics line, its positions and its fills", async ({ page, request }) => {
  const status = await (await cli(request, ["paper", "status"])).json();
  expect(status.data.session.alpha).toBe(ALPHA);
  await page.goto("/paper");
  await expect(page.getByRole("heading", { level: 1, name: "Paper" })).toBeVisible();
  await expect(page.getByText(`${ALPHA} on ${PROFILE}, 1d bars`)).toBeVisible();
  await expect(page.getByText("Running", { exact: true }).first()).toBeVisible();
  // the session is in the address
  await expect(page).toHaveURL(new RegExp(`[?&]session=${status.data.session.id}`));
  // the account and the metrics line, in the order of Spec 16 section 17.5
  const account = page.getByRole("list", { name: "Account of the session" });
  await expect(account).toBeVisible();
  await expect(account.getByText("Equity", { exact: true })).toBeVisible();
  const line = page.getByRole("group", { name: `Result of session ${status.data.session.id}` });
  await expect(line.getByRole("term")).toHaveText(["Return", "Sharpe", "MDD", "Fee rate / Turnover", "Win rate", "Bars", "Fills", "Decisions"]);
  await expect(page.getByRole("table", { name: "Positions" }).or(page.getByText(/^No open positions/))).toBeVisible();
  await expect(page.getByRole("table", { name: "Fills, newest first" })).toBeVisible();
  // the table the person opens is in the address
  await page.getByRole("radio", { name: "Decisions" }).click();
  await expect(page).toHaveURL(/[?&]table=decisions/);
  await expect(page.getByRole("table", { name: "Decisions, newest first" })).toBeVisible();
  // an alpha's session has no version line and no members
  await expect(page.getByText("Netting, costs and limits")).toHaveCount(0);
  // the drift card of the live accounts stays under the screen
  await expect(page.getByRole("region", { name: "Drift & slippage" })).toBeVisible();
});

test("paper: Pause and Resume change the session's state after a confirmation", async ({ page, request }) => {
  await page.goto("/paper");
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  const box = page.getByRole("dialog");
  await expect(box.getByText(/^Pause paper session /)).toBeVisible();
  await box.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(page.getByText("Paused: no orders are placed")).toBeVisible();
  expect(await stateOf(request)).toBe("paused");
  await page.getByRole("button", { name: "Resume", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Resume", exact: true }).click();
  await expect(page.getByRole("button", { name: "Pause", exact: true })).toBeVisible();
  await expect(page.getByText("Paused: no orders are placed")).toHaveCount(0);
  expect(await stateOf(request)).toBe("running");
});

test("paper: Stop asks first, and ends the session", async ({ page, request }) => {
  await page.goto("/paper");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  const box = page.getByRole("dialog");
  await box.getByRole("button", { name: "Cancel" }).click();
  await expect(box).toHaveCount(0);
  expect(await stateOf(request)).toBe("running");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Stop session" }).click();
  await expect(page.getByText("This session has stopped")).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop", exact: true })).toHaveCount(0);
  expect(await stateOf(request)).toBe("stopped");
});

test("studio: risk controls and compare show raw, managed and benchmark", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=code");
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await page.getByRole("button", { name: /Risk controls/ }).click();
  await page.getByLabel("Stop loss %").fill("3");
  await page.getByRole("button", { name: /Compare with risk controls/ }).click();
  await expect(page.getByRole("columnheader", { name: "managed" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("columnheader", { name: "raw" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "benchmark" })).toBeVisible();
});
