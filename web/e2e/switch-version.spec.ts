import { expect, test, type APIRequestContext, type Page, type Route } from "@playwright/test";
import { cli } from "./cli";

// The switch dialog (S-42, Spec 16 section 18.39) on a real server with a temporary home: the examples are generated, a
// strategy of two example alphas is fitted and saved, and the bundled `fake` connector gets a sandbox account, all through the
// `cli` helper. Nothing here reaches a venue and no real account exists in the home. The dialog previews the version on the
// sandbox account and shows each gate in words; a gate that stops it keeps Confirm off and changes nothing.
//
// What this home cannot make is a switch that passes: the paper stage needs 14 days of a live feed, and a live account needs a
// venue. The passed, live and confirmed states are therefore driven with answers recorded from the command's document
// (`vt.strategies.assign.v1`) that the page is served in place of the server's, and the spec checks the argv the page sends.
// A version on Paper needs no paper stage, so that one is picked and confirmed for real, on an account of its own.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const DATASET = "e2e_switch_data";
const PROFILE = "sim_perp_example";
const ALPHAS = ["demo_momentum", "demo_reversion"];
const NAME = "e2e_switch";
const ACCOUNT = "fake:e2e-sw";
const UNSIGNED = "fake:e2e-unsigned";
/** A version of one alpha that names no target: the person picks its symbol. */
const PICK = "e2e_pick";
const PICK_ACCOUNT = "fake:e2e-pick";

test.use({ viewport: { width: 1600, height: 1000 } });

/** A command through the gateway whose answer must be ok. */
async function ok(request: APIRequestContext, argv: string[], stdin?: string): Promise<Record<string, unknown>> {
  const out = await (await request.post("/api/v1/cli", { data: { argv, stdin: stdin ?? null } })).json();
  expect(out.ok, `${argv.join(" ")}: ${JSON.stringify(out.error)}`).toBe(true);
  return out.data as Record<string, unknown>;
}

const quietly = (request: APIRequestContext, argv: string[]) => cli(request, argv).catch(() => undefined);

interface AccountRow {
  key: string;
  strategy: { active: { name: string; version: number } | null; pending: { name: string | null; version: number | null } | null } | null;
}

/** What `connectors accounts` says the account runs, read from the server. */
async function strategyOf(request: APIRequestContext, key = ACCOUNT) {
  const rows = (await ok(request, ["connectors", "accounts"])).accounts as AccountRow[];
  const found = rows.find((row) => row.key === key)?.strategy ?? null;
  return found && (found.active || found.pending) ? found : null;
}

const changes = async (request: APIRequestContext) => ((await ok(request, ["strategies", "history", ACCOUNT])).items as unknown[]).length;

/** The argv of every command the page sends to the gateway. */
function watchCommands(page: Page): string[][] {
  const sent: string[][] = [];
  page.on("request", (call) => {
    if (call.method() === "POST" && call.url().endsWith("/api/v1/cli")) sent.push((call.postDataJSON() as { argv: string[] }).argv);
  });
  return sent;
}

const isSwitch = (argv: string[]) => argv[0] === "strategies" && (argv[1] === "assign" || argv[1] === "unassign");

let before: { datasets: string[]; alphas: string[] } | null = null;

async function stored(request: APIRequestContext) {
  return {
    datasets: ((await ok(request, ["data", "list"])).items as { id: string }[]).map((item) => item.id),
    alphas: ((await ok(request, ["alphas", "list"])).items as { name: string }[]).map((item) => item.name),
  };
}

const CREDENTIALS = JSON.stringify({ api_key: "fake-value", api_secret: "fake-value" });

test.beforeAll(async ({ request }) => {
  test.setTimeout(600_000);
  for (const key of [ACCOUNT, UNSIGNED, PICK_ACCOUNT]) await quietly(request, ["connectors", "remove", key, "--yes"]);
  before = await stored(request);
  // A run of the examples before this file leaves its marker and takes the data away: --force makes them again.
  await ok(request, ["examples", "generate", "--force"]);
  // The fake connector lists BTCUSDT and ETHUSDT: a dataset of those two gives the switch orders it can price.
  await ok(request, ["data", "download", "--source", "synthetic", "--market", "random-walk", "--symbols", "BTCUSDT,ETHUSDT", "--id", DATASET, "--interval", "1d", "--start", "2021-01-01", "--end", "2026-11-30"]);
  const fit = await ok(request, [
    "strategies",
    "fit",
    "--request-json",
    JSON.stringify({ dataset: DATASET, profile: PROFILE, candidates: ALPHAS.map((alpha) => ({ alpha, params: {} })), weights: { method: "equal", cap: 0.6 } }),
  ]);
  await ok(request, ["strategies", "save", String(fit.run), "--name", NAME, "--note", "for the switch dialog"]);
  await ok(request, ["connectors", "add", "fake", "--account", "e2e-sw", "--fields-file", "-"], CREDENTIALS);
  await ok(request, ["connectors", "auth", ACCOUNT, "--fields-file", "-"], CREDENTIALS);
  await ok(request, ["connectors", "enable", ACCOUNT, "--max-order-value=100000000", "--caps-currency=USDT"]);
  // A second account that never signed in: its preview cannot read the account.
  await ok(request, ["connectors", "add", "fake", "--account", "e2e-unsigned", "--fields-file", "-"], CREDENTIALS);
  // One alpha alone, reproduced: Paper takes it, and its symbol is open.
  const alone = await ok(request, [
    "strategies",
    "fit",
    "--request-json",
    JSON.stringify({ dataset: DATASET, profile: PROFILE, candidates: [{ alpha: "demo_momentum", params: {} }], weights: { method: "equal", cap: 1 } }),
  ]);
  await ok(request, ["strategies", "save", String(alone.run), "--name", PICK, "--note", "for the choice of a symbol"]);
  await ok(request, ["strategies", "reproduce", `${PICK}@1`]);
  await ok(request, ["connectors", "add", "fake", "--account", "e2e-pick", "--fields-file", "-"], CREDENTIALS);
  await ok(request, ["connectors", "auth", PICK_ACCOUNT, "--fields-file", "-"], CREDENTIALS);
  await ok(request, ["connectors", "enable", PICK_ACCOUNT, "--max-order-value=100000000", "--caps-currency=USDT"]);
});

test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  for (const key of [ACCOUNT, UNSIGNED, PICK_ACCOUNT]) await quietly(api, ["connectors", "remove", key, "--yes"]);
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
  const sent = watchCommands(page);
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  const dialog = page.getByRole("dialog", { name: `Switch ${ACCOUNT} to ${NAME}@1` });
  const gates = dialog.getByRole("table", { name: "Gates of this switch" });
  await expect(gates).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("Sandbox")).toBeVisible();
  await expect(dialog.getByText(`No version to ${NAME}@1`)).toBeVisible();

  // Each gate is a row in words, in the command's order, with its result.
  const rows = await gates.getByRole("row").evaluateAll((all) =>
    all.slice(1).map((row) => [...row.querySelectorAll("td")].map((cell) => cell.textContent ?? "")),
  );
  expect(rows.map((row) => row[0])).toEqual(["Reproducible", "Results shown", "Paper stage", "Trade diff", "Limits", "No open orders"]);
  expect(rows.map((row) => row[1])).toEqual(["Not passed", "Passed", "Not passed", "Passed", "Not passed", "Passed"]);
  expect(rows[0]?.[2]).toContain(`${NAME}@1 was never reproduced`);
  expect(rows[2]?.[2]).toContain("no paper session");
  expect(rows[4]?.[2]).toContain("the account has cash");
  await expect(dialog.getByText("Confirm is off: Reproducible, Paper stage and Limits did not pass.")).toBeVisible();
  // The orders and their total are the command's.
  await expect(dialog.getByRole("table", { name: "Orders of the switch" })).toBeVisible();
  await expect(dialog.getByText(/^\d+ orders?, estimated cost [\d,.]+ USDT in total$/)).toBeVisible();
  const confirm = dialog.getByRole("button", { name: /^Confirm/ });
  await expect(confirm).toBeDisabled();
  await shot(page, "switch-blocked");

  // Reproduce the version: its gate passes, the paper stage still stops the switch, and Confirm stays off.
  await ok(request, ["strategies", "reproduce", `${NAME}@1`]);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  await expect(gates).toBeVisible({ timeout: 60_000 });
  await expect(gates.getByRole("row", { name: /Reproducible.*Passed/ })).toBeVisible();
  await expect(gates.getByRole("row", { name: /Paper stage.*Not passed/ })).toBeVisible();
  await expect(confirm).toBeDisabled();

  // Nothing was confirmed: only previews went out, and the account runs what it did.
  expect(sent.filter(isSwitch).length).toBeGreaterThanOrEqual(2);
  expect(sent.filter((argv) => argv.includes("--confirm"))).toEqual([]);
  for (const argv of sent.filter(isSwitch)) expect(argv).toEqual(["strategies", "assign", ACCOUNT, `${NAME}@1`]);
  expect(await strategyOf(request)).toBeNull();
  expect(await changes(request)).toBe(0);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(new RegExp(`/live/accounts\\?account=${ACCOUNT}$`));
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await strategyOf(request)).toBeNull();
});

test("an account that cannot be read shows the error of the preview, with Try again, and no Confirm", async ({ page }) => {
  const sent = watchCommands(page);
  await page.goto(`/live/accounts?account=${UNSIGNED}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("The preview did not load")).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText(/authentication is required/)).toBeVisible();
  await expect(dialog.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
  await shot(page, "switch-error");
  await dialog.getByRole("button", { name: "Try again" }).click();
  await expect(dialog.getByText("The preview did not load")).toBeVisible({ timeout: 60_000 });
  expect(sent.filter(isSwitch)).toEqual([
    ["strategies", "assign", UNSIGNED, `${NAME}@1`],
    ["strategies", "assign", UNSIGNED, `${NAME}@1`],
  ]);
});

// ------------------------------------------------------------------------------------------------ recorded answers

const GATES = (live: boolean) => [
  { gate: "reproducible", ok: true, detail: "reproduced on engine 0.1.0 by run r_5b0e8d64, 2026-12-08" },
  { gate: "results_shown", ok: true, detail: "the out-of-sample, in-sample and equal-weight blocks and 4 notes (3 warnings) are in the preview; the confirm carries its preview_id" },
  { gate: "paper_stage", ok: true, detail: "14 days and 100 decided bars of e2e_switch@1 on a live feed, 100 of 100 checked decisions matched (session p_7c3e91d2 of e2e_switch@1)" },
  ...(live
    ? [
        { gate: "sandbox_stage", ok: true, detail: "e2e_switch@1 ran 14 days and 23 fills on fake:e2e-sw, no error" },
        { gate: "holdout_looked_at", ok: true, detail: "1 look, 2026-12-01, web:trader" },
      ]
    : []),
  { gate: "trade_diff", ok: true, detail: "3 orders, estimated cost 0.11 USDT" },
  { gate: "limits", ok: true, detail: "3 orders pass the account's caps, the risk settings and its cash" },
  { gate: "no_open_orders", ok: true, detail: "no open orders" },
];

const BLOCK = { total_return: 0.4, sharpe_ratio: 1.2, annual_volatility: 0.14, max_drawdown: -0.16, fee_rate: 0.03, turnover: 9.8, cost_drag: 0.012, win_rate: 0.53, round_trips: 120 };

/** `vt.strategies.assign.v1` as the command writes it for a switch that passed: the est_cost is the command's own total. */
const recorded = (id: string, environment: "SANDBOX" | "LIVE", confirmed: boolean) => ({
  preview_id: id,
  account: ACCOUNT,
  environment,
  action: "assign",
  from: null,
  to: { strategy: NAME, version: 1 },
  effective_from: "2026-12-12T00:00:00Z",
  gates: GATES(environment === "LIVE"),
  results: { metrics: { out_of_sample: BLOCK, in_sample: BLOCK, equal_weight: BLOCK }, warnings: [{ code: "oos_ratio", severity: "warning", message: "The out-of-sample Sharpe is low against the in-sample one.", detail: {} }] },
  trades: [
    { symbol: "BTCUSDT", side: "SELL", qty: "0.00031", value: "30.18", est_cost: "0.08" },
    { symbol: "ETHUSDT", side: "BUY", qty: "0.0112", value: "41.80", est_cost: "0.07" },
  ],
  est_cost: "0.11",
  currency: "USDT",
  confirmed: confirmed ? { by: "web:e2e", at: "2026-12-11T09:00:00Z" } : null,
  ok: true,
});

/** Serves the page the recorded preview, and a confirm that must carry that preview's id, in place of the server's answer;
 * every other command goes to the server. Returns what the page asked for. */
async function serveRecorded(page: Page, environment: "SANDBOX" | "LIVE", options: { delayMs?: number } = {}) {
  const id = environment === "LIVE" ? "ap_41cf831d3aab6cf0" : "ap_9a3c27e1b04d6f58";
  const asked: string[][] = [];
  await page.route("**/api/v1/cli", async (route: Route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (!isSwitch(argv)) return route.continue();
    asked.push(argv);
    if (options.delayMs) await new Promise((resolve) => setTimeout(resolve, options.delayMs));
    const confirming = argv.includes("--confirm");
    const stale = confirming && argv.at(-1) !== id;
    const envelope = stale
      ? { ok: false, schema: "vt.error.v1", error: { code: "STRATEGY_GATE", message: `${ACCOUNT} has changed since the preview (the versions, the positions or the decision bar). Preview again.` } }
      : { ok: true, schema: "vt.strategies.assign.v1", data: recorded(id, environment, confirming) };
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(envelope) });
  });
  return { id, asked };
}

test("loading: the gates draw as a loading part with its name until the preview answers", async ({ page }) => {
  await serveRecorded(page, "SANDBOX", { delayMs: 2500 });
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Checking the gates...")).toBeVisible();
  await expect(dialog.getByRole("status", { name: "Checking the gates" })).toBeVisible();
  await expect(dialog.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
  await shot(page, "switch-loading");
  await expect(dialog.getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 30_000 });
});

test("a passed switch on a sandbox account asks for no key, and one press sends one confirm with the preview's id", async ({ page, request }) => {
  const { id, asked } = await serveRecorded(page, "SANDBOX");
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  const dialog = page.getByRole("dialog", { name: `Switch ${ACCOUNT} to ${NAME}@1` });
  await expect(dialog.getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("6 of 6 passed")).toBeVisible();
  await expect(dialog.getByText("Results of e2e_switch@1")).toBeVisible();
  await expect(dialog.getByRole("textbox")).toHaveCount(0);
  const confirm = dialog.getByRole("button", { name: /^Confirm/ });
  await expect(confirm).toBeEnabled();
  await shot(page, "switch-passed-sandbox");
  await confirm.dblclick();
  await expect(dialog.getByText("Switch recorded")).toBeVisible();
  await shot(page, "switch-confirmed");
  const confirms = asked.filter((argv) => argv.includes("--confirm"));
  expect(confirms).toEqual([["strategies", "assign", ACCOUNT, `${NAME}@1`, "--confirm", id]]);
  // The server was never asked to record anything: its account still runs nothing.
  expect(await strategyOf(request)).toBeNull();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(page).toHaveURL(new RegExp(`/live/accounts\\?account=${ACCOUNT}$`));
});

test("a passed switch on a live account asks for its key typed in full before Confirm is on", async ({ page }) => {
  const { id, asked } = await serveRecorded(page, "LIVE");
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=${encodeURIComponent(`${NAME}@1`)}`);
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("Real money")).toBeVisible();
  await expect(dialog.getByText("8 of 8 passed")).toBeVisible();
  const confirm = dialog.getByRole("button", { name: /^Confirm/ });
  const key = dialog.getByRole("textbox", { name: `Type ${ACCOUNT} to confirm a live account` });
  await expect(confirm).toBeDisabled();
  for (const wrong of ["", ACCOUNT.toUpperCase(), `${ACCOUNT} `, ACCOUNT.slice(0, -1)]) {
    await key.fill(wrong);
    await expect(confirm).toBeDisabled();
  }
  await shot(page, "switch-live-typing");
  await key.fill(ACCOUNT);
  await expect(confirm).toBeEnabled();
  await shot(page, "switch-passed-live");
  await confirm.click();
  await expect(dialog.getByText("Switch recorded")).toBeVisible();
  expect(asked.filter((argv) => argv.includes("--confirm"))).toEqual([["strategies", "assign", ACCOUNT, `${NAME}@1`, "--confirm", id]]);
});

test("a roll back and an unassign send their own argv, and a reload with `assign` previews again and confirms nothing", async ({ page }) => {
  const { asked } = await serveRecorded(page, "SANDBOX");
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=rollback`);
  await expect(page.getByRole("dialog").getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 60_000 });
  await page.reload();
  await expect(page.getByRole("dialog").getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 60_000 });
  await page.goto(`/live/accounts?account=${ACCOUNT}&assign=none`);
  await expect(page.getByRole("dialog").getByRole("heading", { name: `Unassign ${ACCOUNT}` })).toBeVisible();
  await expect(page.getByRole("dialog").getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 60_000 });
  expect(asked).toEqual([
    ["strategies", "assign", ACCOUNT, "--rollback"],
    ["strategies", "assign", ACCOUNT, "--rollback"],
    ["strategies", "unassign", ACCOUNT],
  ]);
});

test("the version line shows on the account center from the `strategy` of `connectors accounts`, and the account detail's Run section reads `live slot`", async ({ page }) => {
  // The Agent Dock, open by default and 560 px wide since UX-08j, narrows the accounts below the width that shows Version.
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  // The real answer with a version put on the account: this home cannot hold one that was confirmed.
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv[0] !== "connectors" || argv[1] !== "accounts") return route.continue();
    const answer = await route.fetch();
    const body = (await answer.json()) as { data: { accounts: Record<string, unknown>[] } };
    for (const row of body.data.accounts) {
      if (row.key === ACCOUNT) {
        row.strategy = { active: { name: NAME, version: 1, since: "2026-12-01T00:00:00Z", due: false }, pending: { name: NAME, version: 2, effective_from: "2026-12-12T00:00:00Z" } };
      }
    }
    return route.fulfill({ response: answer, body: JSON.stringify(body) });
  });
  await page.goto("/live/accounts");
  await expect(page.getByText(`${NAME}@1`).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("@2 from 12 Dec").first()).toBeVisible();
  await shot(page, "version-line-center");
  // The account detail says what runs from `live slot`, which reads the confirmed assignments: this home has none.
  await page.goto(`/live/accounts?account=${ACCOUNT}`);
  await expect(page.getByRole("heading", { name: "Run", exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Nothing runs on this account")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Choose what to run" })).toBeEnabled();
  await shot(page, "version-line-detail");
});

test("the strategy detail's buttons open the dialog through the address and send nothing themselves", async ({ page }) => {
  const sent = watchCommands(page);
  // The real answer with a row put on the runs view: this home cannot hold an account that runs a version (a confirm waits for its bar).
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv[0] !== "strategies" || argv[1] !== "show") return route.continue();
    const answer = await route.fetch();
    const body = (await answer.json()) as { data: { accounts: unknown[] } };
    body.data.accounts = [{ account: ACCOUNT, environment: "SANDBOX", version: 1, state: "active", since: "2026-12-01T00:00:00Z" }];
    return route.fulfill({ response: answer, body: JSON.stringify(body) });
  });
  await page.goto(`/research/strategies/${NAME}?view=runs`);
  const accounts = page.getByRole("table", { name: `Accounts on a version of ${NAME}` });
  await expect(accounts).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Switch an account" })).toBeVisible();
  expect(sent.filter((argv) => argv[0] === "strategies" && (argv[1] === "assign" || argv[1] === "unassign"))).toEqual([]);

  // More > Unassign opens the dialog through the address; its preview is the only change-family command sent, and it is not a confirm.
  await accounts.getByRole("button", { name: `More changes of ${ACCOUNT}` }).click();
  await expect(page.getByRole("menuitem", { name: /Roll back/ })).toBeVisible();
  await shot(page, "strategy-detail-switch");
  await page.getByRole("menuitem", { name: /Unassign/ }).click();
  await expect(page).toHaveURL(new RegExp(`assign=none&account=${ACCOUNT}`));
  const dialog = page.getByRole("dialog", { name: `Unassign ${ACCOUNT}` });
  await expect(dialog).toBeVisible({ timeout: 60_000 });
  // The account runs no version on this server, so the command may answer with its own words instead of the gates: either way it is the preview.
  const family = () => sent.filter((argv) => argv[0] === "strategies" && (argv[1] === "assign" || argv[1] === "unassign"));
  await expect.poll(() => family().length, { timeout: 60_000 }).toBe(1);
  expect(family()).toEqual([["strategies", "unassign", ACCOUNT]]);
  await expect(dialog.getByRole("button", { name: /^Confirm/ })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page).toHaveURL(new RegExp(`/research/strategies/${NAME}\\?view=runs$`));
});

// ------------------------------------------------------------------------------------------------ the symbol, and Paper or Live

/** Opens the change flow of the account and goes to its Target step with the version of one alpha. */
async function toTarget(page: Page) {
  await page.goto(`/live/accounts?account=${PICK_ACCOUNT}&run=change`);
  const dialog = page.getByRole("dialog", { name: `Change what runs on ${PICK_ACCOUNT}` });
  await expect(dialog).toBeVisible({ timeout: 60_000 });
  await dialog.getByRole("radio", { name: "Strategy" }).click();
  await dialog.getByRole("button", { name: "Next", exact: true }).click();
  const found = page.getByRole("option", { name: new RegExp(`${PICK}@1`) });
  // A list that opens as the dialog draws its rows may close again: open it until the row stays.
  await expect(async () => {
    if (!(await found.isVisible())) await dialog.getByRole("button", { name: /^Choose a strategy/ }).click();
    await expect(found).toBeVisible({ timeout: 5_000 });
  }).toPass({ timeout: 60_000 });
  await found.click();
  await dialog.getByRole("button", { name: "Next", exact: true }).click();
  await expect(dialog.getByText("Step 3 of 5")).toBeVisible();
  return dialog;
}

async function pickSymbol(page: Page, dialog: ReturnType<Page["getByRole"]>, symbol: string) {
  const option = page.getByRole("option", { name: new RegExp(`^${symbol}`) });
  await expect(async () => {
    if (!(await option.isVisible())) await dialog.getByRole("button", { name: /^Choose the symbol/ }).click();
    await expect(option).toBeVisible({ timeout: 5_000 });
  }).toPass({ timeout: 30_000 });
  await option.click();
}

test("Live is locked while a gate is open, and on an account that is not a demo account; Paper is not", async ({ page }) => {
  // The server refuses Live on the `fake` account, which has no demo host. The same answer with Live allowed shows the gates.
  let allowed = false;
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (!allowed || argv[0] !== "live" || argv[1] !== "slot") return route.continue();
    const answer = await route.fetch();
    const body = (await answer.json()) as { data: { modes: unknown[] } };
    body.data.modes = [{ mode: "paper", available: true, reason: null }, { mode: "live", available: true, reason: null }];
    return route.fulfill({ response: answer, body: JSON.stringify(body) });
  });
  for (const step of ["refused", "gates"] as const) {
    allowed = step === "gates";
    const dialog = await toTarget(page);
    await expect(dialog.getByRole("button", { name: "Next", exact: true })).toBeDisabled();
    await pickSymbol(page, dialog, "BTCUSDT");
    await dialog.getByRole("button", { name: "Next", exact: true }).click();
    await expect(dialog.getByRole("radio", { name: "Paper" })).toBeChecked();
    await expect(dialog.getByRole("radio", { name: "Live" })).toBeDisabled();
    await expect(dialog.getByText("Live is locked")).toBeVisible();
    await expect(dialog.getByText(step === "gates" ? "Every gate must pass first. Still open:" : /is not proved to be a demo account/)).toBeVisible();
    await expect(dialog.getByText("0 of 14 days").first()).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Next", exact: true })).toBeEnabled();
    await shot(page, `choice-live-locked-${step}`);
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
});

test("a person picks a symbol and Paper, the server records it, the card says that no order is sent, and none was", async ({ page, request }) => {
  const sent = watchCommands(page);
  const dialog = await toTarget(page);
  await pickSymbol(page, dialog, "ETHUSDT");
  await dialog.getByRole("button", { name: "Next", exact: true }).click();
  await expect(dialog.getByText(/^It decides on every bar and sends no order\./)).toBeVisible();
  await dialog.getByRole("button", { name: "Next", exact: true }).click();
  await expect(dialog.getByRole("table", { name: "Gates of this switch" })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("Paper: no order is sent")).toBeVisible();
  await expect(dialog.getByText("These are the orders it would send. On paper none of them is sent.")).toBeVisible();
  await shot(page, "choice-review-paper");
  await dialog.getByRole("button", { name: /^Assign/ }).click();
  await expect(dialog.getByText("Assigned", { exact: true })).toBeVisible({ timeout: 60_000 });
  await dialog.getByRole("button", { name: "Done" }).click();

  // The change waits for its bar, with what was chosen.
  await expect(page.getByText(new RegExp(`^Next: ${PICK}@1 \\(Paper ETHUSDT\\), from the bar that closes at `))).toBeVisible({ timeout: 60_000 });
  const slot = await ok(request, ["live", "slot", PICK_ACCOUNT]);
  expect(slot.pending).toMatchObject({ strategy: PICK, version: 1, run_mode: "paper", picked: ["ETHUSDT"] });
  const [preview, confirm] = sent.filter(isSwitch);
  expect(preview).toEqual(expect.arrayContaining(["--mode", "paper", "--symbol", "ETHUSDT"]));
  expect(confirm?.slice(0, preview?.length)).toEqual(preview);
  expect(confirm?.at(-2)).toBe("--confirm");

  // Its bar is tomorrow's: the card of a running slot is the server's answer with the waiting row put in force.
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv[0] !== "live" || argv[1] !== "slot") return route.continue();
    const answer = await route.fetch();
    const body = (await answer.json()) as { data: Record<string, unknown> };
    const waiting = slot.pending as { run_mode: string; picked: string[]; effective_from: string };
    body.data.slot = {
      account: PICK_ACCOUNT, source: "alpha", name: "demo_momentum", strategy: `${PICK}@1`, version: 1, members: 1, member_names: ["demo_momentum"], symbols: [], mode: "paper",
      run_mode: waiting.run_mode, picked: waiting.picked, since: waiting.effective_from, last_signal: null, record: null, gates: [], can_roll_back: false, later: false,
    };
    body.data.pending = null;
    return route.fulfill({ response: answer, body: JSON.stringify(body) });
  });
  await page.goto(`/live/accounts?account=${PICK_ACCOUNT}`);
  await expect(page.getByText("Paper: no order is sent")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("ETHUSDT").first()).toBeVisible();
  await shot(page, "choice-card-paper");

  // The venue holds no order of it, open or done.
  const orders = await ok(request, ["connectors", "orders", PICK_ACCOUNT]);
  expect(orders.open_orders).toEqual([]);
  expect(orders.history).toEqual([]);
});
