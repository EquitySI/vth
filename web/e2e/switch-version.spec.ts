import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The switch dialog (S-42, Spec 16 section 18.39) on a real server with a temporary home: the examples are generated, a
// strategy of two example alphas is fitted and saved, and the bundled `fake` connector gets a sandbox account, all through the
// `cli` helper. Nothing here reaches a venue and no real account exists in the home. The dialog previews the version on the
// sandbox account and shows each gate in words; a gate that stops it keeps Confirm off and changes nothing. A live account
// cannot exist without a venue, so its dialog (the typed key) is drawn from a recorded answer served to the page.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const DATASET = "example_sim";
const PROFILE = "binance_perp";
const ALPHAS = ["demo_momentum", "demo_reversion"];
const NAME = "e2e_switch";
const ACCOUNT = "fake:e2e-sw";

test.use({ viewport: { width: 1600, height: 1000 } });

/** A command through the gateway whose answer must be ok. */
async function ok(request: APIRequestContext, argv: string[], stdin?: string): Promise<Record<string, unknown>> {
  const out = await (await request.post("/api/v1/cli", { data: { argv, stdin: stdin ?? null } })).json();
  expect(out.ok, `${argv.join(" ")}: ${JSON.stringify(out.error)}`).toBe(true);
  return out.data as Record<string, unknown>;
}

const quietly = (request: APIRequestContext, argv: string[]) => cli(request, argv).catch(() => undefined);

/** What `connectors accounts` says the account runs. */
async function strategyOf(request: APIRequestContext) {
  const rows = (await ok(request, ["connectors", "accounts"])).accounts as { key: string; strategy: { active: { name: string; version: number } | null; pending: { name: string | null; version: number | null } | null } | null }[];
  return rows.find((row) => row.key === ACCOUNT)?.strategy ?? null;
}

const history = async (request: APIRequestContext) => ((await ok(request, ["strategies", "history", ACCOUNT])).items as unknown[]).length;

let before: { datasets: string[]; alphas: string[] } | null = null;

async function stored(request: APIRequestContext) {
  return {
    datasets: ((await ok(request, ["data", "list"])).items as { id: string }[]).map((item) => item.id),
    alphas: ((await ok(request, ["alphas", "list"])).items as { name: string }[]).map((item) => item.name),
  };
}

test.beforeAll(async ({ request }) => {
  test.setTimeout(600_000);
  await quietly(request, ["connectors", "remove", ACCOUNT, "--yes"]);
  before = await stored(request);
  await ok(request, ["examples", "generate", "--force"]);
  const fit = await ok(
    request,
    [
      "strategies",
      "fit",
      "--request-json",
      JSON.stringify({
        dataset: DATASET,
        profile: PROFILE,
        candidates: ALPHAS.map((alpha) => ({ alpha, params: {} })),
        weights: { method: "equal", cap: 0.6 },
      }),
    ],
  );
  await ok(request, ["strategies", "save", String(fit.run), "--name", NAME, "--note", "for the switch dialog"]);
  await ok(request, ["connectors", "add", "fake", "--account", "e2e-sw", "--fields-file", "-"], JSON.stringify({ api_key: "fake-value", api_secret: "fake-value" }));
});

test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  await quietly(api, ["connectors", "remove", ACCOUNT, "--yes"]);
  for (const bot of ["demo-researcher", "demo-backtester", "demo-risk"]) await quietly(api, ["bots", "delete", bot, "--purge"]);
  await quietly(api, ["departments", "delete", "research", "--force"]);
  if (before) {
    const kept = before;
    const now = await stored(api);
    for (const id of now.datasets.filter((id) => !kept.datasets.includes(id))) await quietly(api, ["data", "delete", id]);
    for (const name of now.alphas.filter((name) => !kept.alphas.includes(name))) await quietly(api, ["alphas", "delete", name]);
    await quietly(api, ["ohlcv", "delete", "--sources", "synthetic", "--markets", "factor-sim"]);
  }
  await api.dispose();
});

test("the dialog previews the version on the sandbox account, shows each gate in words, and a gate that stops it keeps Confirm off and changes nothing", async ({ page, request }) => {
  const sent: string[][] = [];
  page.on("request", (call) => {
    if (call.method() === "POST" && call.url().endsWith("/api/v1/cli")) sent.push((call.postDataJSON() as { argv: string[] }).argv);
  });
  await page.goto(`/connectors?account=${ACCOUNT}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  const dialog = page.getByRole("dialog", { name: `Switch ${ACCOUNT} to ${NAME}@1` });
  await expect(dialog).toBeVisible();
  const gates = dialog.getByRole("table", { name: "Gates of this switch" });
  await expect(gates).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("Sandbox")).toBeVisible();
  // Each gate is a row in words, with its result; the order is the command's.
  const names = await gates.getByRole("row").evaluateAll((rows) => rows.slice(1).map((row) => row.querySelector("td")?.textContent ?? ""));
  expect(names.length).toBeGreaterThanOrEqual(4);
  expect(names.slice(0, 2)).toEqual(["Reproducible", "Results shown"]);
  expect(names).toContain("Paper stage");
  await expect(gates.getByText("Not passed").first()).toBeVisible();
  const confirm = dialog.getByRole("button", { name: /^Confirm/ });
  await expect(confirm).toBeDisabled();
  await shot(page, "switch-blocked");
  await confirm.click({ force: true }).catch(() => undefined);

  // Nothing was confirmed, and the account runs what it did.
  expect(sent.filter((argv) => argv.includes("--confirm"))).toEqual([]);
  expect(sent.filter((argv) => argv[1] === "assign")).toEqual([["strategies", "assign", ACCOUNT, `${NAME}@1`]]);
  expect(await strategyOf(request)).toBeNull();
  expect(await history(request)).toBe(0);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(new RegExp(`/connectors\\?account=${ACCOUNT}$`));
});
