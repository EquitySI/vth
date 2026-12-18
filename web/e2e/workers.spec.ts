import { expect, test, type Page } from "@playwright/test";
import { createServer } from "node:net";
import { cli } from "./cli";

/**
 * Workers, Add worker and Jobs on the main against a real server (DIST-06): the System menu opens Workers and Jobs; a
 * main with no worker shows the main's row and Add worker; Add worker walks the steps (the worker's console, the
 * three fields, the fingerprint compared by eye) and `nodes add` to a closed loopback port says the worker cannot be
 * reached and keeps the fields; a download placed with `--on main` is a job of the Jobs list and its own page. The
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

test("the System menu opens Workers and Jobs", async ({ page }) => {
  await page.goto("/");
  await systemMenu(page).click();
  await page.getByRole("menuitem", { name: "Workers", exact: true }).click();
  await expect(page).toHaveURL(/\/workers$/);
  await expect(page.getByRole("heading", { level: 1, name: "Workers" })).toBeVisible();
  await systemMenu(page).click();
  await page.getByRole("menuitem", { name: "Jobs", exact: true }).click();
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
  expect(sent.filter((argv) => argv[0] === "nodes" && ["add", "revoke"].includes(argv[1] ?? ""))).toEqual([]);
  await page.screenshot({ path: `${SHOTS}/workers-empty.png` });
  await page.getByRole("button", { name: "Add worker" }).first().click();
  await expect(page).toHaveURL(/\/workers\/add$/);
});

test("Add worker walks the steps and a closed address is not reached", async ({ page }) => {
  const closed = `https://127.0.0.1:${await closedPort()}`;
  const sent = recordCommands(page);
  await page.goto("/workers/add");
  await expect(page.getByRole("heading", { level: 1, name: "Add worker" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("vth nodes pair-code", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: "Next: on this main" }).click();

  await page.getByLabel("Worker address").fill(closed);
  await page.getByLabel("Pairing code").fill("abcd2345");
  await page.getByLabel("Fingerprint").fill(FINGERPRINT);
  await page.getByRole("button", { name: "Next: compare" }).click();
  await expect(page.getByRole("button", { name: "They match" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/add-compare.png` });

  // They differ: back to the fields, nothing sent.
  await page.getByRole("button", { name: "They differ" }).click();
  await expect(page.getByText("Type the fingerprint again", { exact: true })).toBeVisible();
  expect(sent.filter((argv) => argv[0] === "nodes" && argv[1] === "add")).toEqual([]);

  await page.getByRole("button", { name: "Next: compare" }).click();
  await page.getByRole("button", { name: "They match" }).click();
  await page.getByRole("button", { name: "Add worker" }).click();
  await expect(page.getByText(`Cannot reach ${closed}`, { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel("Worker address")).toHaveValue(closed);
  await page.screenshot({ path: `${SHOTS}/add-unreachable.png` });
  const adds = sent.filter((argv) => argv[0] === "nodes" && argv[1] === "add");
  expect(adds).toEqual([["nodes", "add", closed, "--code", "ABCD-2345", "--fp", FINGERPRINT]]);
});

test("a download placed on the main is a job of the Jobs list and has its own page", async ({ page, request }) => {
  const argv = ["data", "download", "--source", "synthetic", "--market", "random-walk", "--symbols", "AAA", "--id", "e2e-workers-job"];
  const placed = await (await cli(request, [...argv, "--interval", "1d", "--start", "2024-01-01", "--end", "2024-02-01", "--on", "main"])).json();
  expect(placed.ok, JSON.stringify(placed.error)).toBe(true);
  const listed = await (await cli(request, ["jobs", "list"])).json();
  expect(listed.ok, JSON.stringify(listed.error)).toBe(true);
  const job = (listed.data as { items: { id: string; command: string; placement: string }[] }).items[0];
  expect(job).toMatchObject({ id: placed.data.dispatch.job_id, command: "data download", placement: "main: named by you" });

  await page.goto("/jobs");
  await expect(page.getByRole("heading", { level: 1, name: "Jobs" })).toBeVisible();
  const open = page.getByRole("button", { name: `Open job ${job?.id}` }).or(page.getByRole("link", { name: `Open job ${job?.id}` }));
  await expect(open.first()).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: `${SHOTS}/jobs-list.png` });
  await open.first().click();
  await expect(page).toHaveURL(new RegExp(`/jobs/${job?.id}$`));
  await expect(page.getByRole("heading", { level: 1, name: `Job ${job?.id}` })).toBeVisible();
  await expect(page.getByText("It ran on the main itself", { exact: false })).toBeVisible();
});
