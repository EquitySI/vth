import { expect, test, type Page } from "@playwright/test";
import { createServer } from "node:net";
import { cli } from "./cli";

/**
 * Workers, Add worker and Jobs on the main against a real server (DIST-06): the System menu opens Workers and Jobs; a
 * main with no worker shows the main's row and Add worker, and the page knows it is the main's console from `nodes self`;
 * Add worker walks the steps (the worker's console, the three fields) and its Check (`nodes add --check`) to a closed
 * loopback port says the worker cannot be reached, stores nothing and keeps the fields; a download placed with
 * `--on main` is a job of the Jobs list, filtered at the main, and its own page with its log; Run on asks `jobs places`. The
 * server's web requests go to the closed port of scripts/web_e2e.py, and the only worker address typed is a closed
 * loopback port, so nothing leaves this computer. Screenshots go to `test-results/workers/`.
 */

const SHOTS = "test-results/workers";

/** A loopback port nothing listens on: taken from the system, then closed. */
function closedPort(): Promise<number> {
  return new Promise((done, fail) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
}
const FINGERPRINT = "ab12".repeat(16);

const systemMenu = (page: Page) => page.getByRole("button", { name: /^(System|Hệ thống)/ });

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      sessionStorage.setItem("seeded", "1");
    }
  });
});

/** Every command the page sends through the gateway, by call. */
function recordCommands(page: Page): string[][] {
  const sent: string[][] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() !== "POST" || !path.startsWith("/api/v1/cli")) return;
    const body = request.postDataJSON() as { argv?: string[] } | null;
    if (body?.argv) sent.push(body.argv);
  });
  return sent;
}

// The System menu has Workers; Jobs is reached from the Workers header (SH-11).
test("the System menu opens Workers, whose header opens Jobs", async ({ page }) => {
  await page.goto("/");
  await systemMenu(page).click();
  await page.getByRole("menuitem", { name: "Workers", exact: true }).click();
  await expect(page).toHaveURL(/\/workers$/);
  await expect(page.getByRole("heading", { level: 1, name: "Workers" })).toBeVisible();
  await systemMenu(page).click();
  await expect(page.getByRole("menuitem", { name: "Jobs", exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "All jobs" }).first().click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByRole("heading", { level: 1, name: "Jobs" })).toBeVisible();
});

test("a main with no worker shows its own row and Add worker", async ({ page, request }) => {
  const body = await (await cli(request, ["nodes", "list"])).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  expect((body.data as { items: unknown[] }).items).toEqual([]);
  const sent = recordCommands(page);
  await page.goto("/workers");
  await expect(page.getByText("No worker yet", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("cell", { name: "This machine", exact: true })).toBeVisible();
  expect(sent.some((argv) => argv[0] === "nodes" && argv[1] === "list")).toBe(true);
  expect(sent.some((argv) => argv[0] === "nodes" && argv[1] === "self")).toBe(true);
  await expect(page.getByRole("button", { name: "Add worker" }).first()).toBeEnabled();
  expect(sent.filter((argv) => argv[0] === "nodes" && ["add", "revoke"].includes(argv[1] ?? ""))).toEqual([]);
  await page.screenshot({ path: `${SHOTS}/workers-empty.png` });
  // The main's own page has the schedules placed on it (FINAL-10): every agent task, and each command that names it.
  await page.goto("/workers/main");
  await expect(page.getByRole("heading", { name: "Schedules placed here" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("The schedules placed here could not be read.")).toHaveCount(0);
  await page.goto("/workers");
  await page.getByRole("button", { name: "Add worker" }).first().click();
  await expect(page).toHaveURL(/\/workers\/add$/);
});

test("Add worker checks the address first: a closed one is not reached and nothing is stored", async ({ page, request }) => {
  const closed = `https://127.0.0.1:${await closedPort()}`;
  const sent = recordCommands(page);
  await page.goto("/workers/add");
  await expect(page.getByRole("heading", { level: 1, name: "Add worker" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("vth nodes pair-code", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: "Next: on this main" }).click();

  await page.getByLabel("Worker address").fill(closed);
  await page.getByLabel("Pairing code").fill("abcd2345");
  await page.getByLabel("Fingerprint").fill(FINGERPRINT);
  await page.getByRole("button", { name: "Check" }).click();
  await expect(page.getByText(`Cannot reach ${closed}`, { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel("Worker address")).toHaveValue(closed);
  await expect(page.getByRole("button", { name: "They match" })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/add-unreachable.png` });
  const adds = sent.filter((argv) => argv[0] === "nodes" && argv[1] === "add");
  expect(adds).toEqual([["nodes", "add", closed, "--code", "ABCD-2345", "--fp", FINGERPRINT, "--check"]]);
  const nodes = await (await cli(request, ["nodes", "list"])).json();
  expect((nodes.data as { items: unknown[] }).items).toEqual([]);
});

test("a download placed on the main is a job of the Jobs list and has its own page", async ({ page, request }) => {
  const argv = ["data", "download", "--source", "synthetic", "--market", "random-walk", "--symbols", "AAA", "--id", "e2e-workers-job"];
  const placed = await (await cli(request, [...argv, "--interval", "1d", "--start", "2024-01-01", "--end", "2024-02-01", "--on", "main"])).json();
  expect(placed.ok, JSON.stringify(placed.error)).toBe(true);
  const listed = await (await cli(request, ["jobs", "list"])).json();
  expect(listed.ok, JSON.stringify(listed.error)).toBe(true);
  const job = (listed.data as { items: { id: string; command: string; placement: string }[] }).items[0];
  expect(job).toMatchObject({ id: placed.data.dispatch.job_id, command: "data download", placement: "main: named by you" });

  const sent = recordCommands(page);
  await page.goto("/jobs?worker=main");
  await expect(page.getByRole("heading", { level: 1, name: "Jobs" })).toBeVisible();
  const open = page.getByRole("button", { name: `Open job ${job?.id}` }).or(page.getByRole("link", { name: `Open job ${job?.id}` }));
  await expect(open.first()).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: `${SHOTS}/jobs-list.png` });
  await open.first().click();
  await expect(page).toHaveURL(new RegExp(`/jobs/${job?.id}$`));
  await expect(page.getByRole("heading", { level: 1, name: `Job ${job?.id}` })).toBeVisible();
  await expect(page.getByText("It ran on the main itself", { exact: false })).toBeVisible();
  expect(sent).toContainEqual(["jobs", "list", "--limit", "200", "--worker", "main"]);
  expect(sent.some((argv) => argv[0] === "jobs" && argv[1] === "show" && argv.includes("--log"))).toBe(true);
});

test("Run on with no worker: the job runs on the main; a download that needs a login has no worker to choose", async ({ page }) => {
  const sent = recordCommands(page);
  await page.goto("/research/alphas/sample_momentum?tab=setup");
  await page.getByRole("combobox", { name: "Dataset" }).click({ timeout: 60_000 });
  await page.getByRole("option", { name: "sample_panel" }).click();
  await expect(page.getByText("No workers: this runs on the main.")).toBeVisible({ timeout: 30_000 });
  expect(sent).toContainEqual(["jobs", "places", "setup", "--alpha", "sample_momentum", "--dataset", "sample_panel"]);
  await page.goto("/research/datasets/download?dataset=binance_spot_1d");
  await expect(page.getByText("Stays on this main: this download needs your broker login. No credential leaves the main.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("combobox", { name: /Run on/ })).toHaveCount(0);
  expect(sent).toContainEqual(["jobs", "places", "download", "--dataset", "binance_spot_1d"]);
  expect(sent.filter((argv) => argv[0] === "nodes" && argv[1] === "ready")).toEqual([]);
});
