import { expect, test, type APIRequestContext } from "@playwright/test";
import { cli } from "./cli";

// Paper (S-17) on `vth serve` with a temporary home: `examples generate` makes the synthetic dataset and the demo alphas,
// and a short `paper start` of an example alpha replays it, so a real session runs on synthetic data. The specs wait for
// the state with web-first assertions and never sleep.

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
  await cli(api, ["paper", "stop"]);
  await api.dispose();
});

const stateOf = async (request: APIRequestContext) => (await (await cli(request, ["paper", "status"])).json()).data.control_state as string;

// A paper session has no page of its own (UX11-18, plan decision 3): `/paper`, and the address of a session, open the
// research lists, where the alphas it runs are. The session itself keeps running, as the CLI says.
test("paper: /paper and a session's address open the research lists, and the session keeps running", async ({ page, request }) => {
  const status = await (await cli(request, ["paper", "status"])).json();
  expect(status.data.session.alpha).toBe(ALPHA);
  await page.goto("/paper");
  await expect(page).toHaveURL(/\/research\/alphas$/);
  await expect(page.getByRole("heading", { level: 1, name: "Alphas" })).toBeVisible();
  await page.goto(`/paper?session=${status.data.session.id}&table=decisions`);
  await expect(page).toHaveURL(/\/research\/alphas$/);
  await expect(page.getByRole("navigation", { name: "Research views" }).getByRole("link", { name: "Alphas", exact: true })).toHaveAttribute("aria-current", "page");
  expect(await stateOf(request)).toBe("running");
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
