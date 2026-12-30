import { type APIRequestContext, type Browser, type Page, expect, test } from "@playwright/test";
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { cli } from "./cli";

// The account page follows the account by itself (Spec 16 section 18.19), in a wide and in the narrowest PC window, against
// a real server and the bundled `fake` connector: no network, no money, every value made up. The connector says it streams,
// but the host of its stream is under `.invalid` and does not exist, so what a second process changes shows by the timed
// reads. With the events of `connectors watch` played back by the test it shows at once.
// Screenshots go to `test-results/account-follow/`.

const SHOTS = "test-results/account-follow";
const WIDTHS = [
  { name: "desktop", viewport: { width: 1400, height: 900 } },
  { name: "narrow", viewport: { width: 1024, height: 800 } },
];

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const python = [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";
let home = "";
/** The account of the test: each has its own, because the journal of a removed account stays. */
let account = "";

async function answer(request: APIRequestContext, argv: string[], stdin: string | null = null) {
  const envelope = await (await request.post("/api/v1/cli", { data: { argv, stdin } })).json();
  expect(envelope.ok, JSON.stringify(envelope.error)).toBe(true);
  return envelope.data;
}

/** Runs `vth` as a process of its own on the server's home, as a person at a terminal does. The fake venue keeps its orders
 * under VT_HOME. */
async function terminal(argv: string[], stdin?: string) {
  const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: root, VT_HOME: home };
  for (const name of ["VT_ALPHAS_DIR", "VT_CONNECTORS"]) delete env[name];
  const running = promisify(execFile)(python, ["-m", "vector_trading.cli.main", ...argv, "--home", home, "--json"], { cwd: root, env });
  running.child.stdin?.end(stdin ?? "");
  const envelope = JSON.parse((await running).stdout.trim().split("\n").at(-1) ?? "{}");
  expect(envelope.ok, JSON.stringify(envelope.error)).toBe(true);
}

const buy = (id: string, qty: string, symbol = "BTCUSDT") =>
  terminal(["connectors", "submit", account, "--order", "-", "--live"], JSON.stringify({ client_order_id: id, symbol, side: "BUY", type: "MARKET", qty }));
const limit = (cap: number) => terminal(["connectors", "enable", account, `--max-order-value=${cap}`, "--caps-currency=USDT"]);

test.beforeEach(async ({ request }) => {
  home = (await answer(request, ["config", "show"])).home;
  const name = `follow-${test.info().line}`;
  account = `fake:${name}`;
  await cli(request, ["connectors", "remove", account, "--yes"]);
  await answer(request, ["connectors", "add", "fake", "--account", name, "--env", "sandbox", "--fields-file", "-"], JSON.stringify({ api_key: "made-up", api_secret: "made-up" }));
  await answer(request, ["connectors", "auth", account]);
  await answer(request, ["connectors", "enable", account, "--max-order-value=50000", "--caps-currency=USDT"]);
});

test.afterEach(async ({ request }) => {
  await cli(request, ["connectors", "remove", account, "--yes"]);
});

/** One page per width, each on the account. */
async function openPages(browser: Browser, prepare: (page: Page) => Promise<void> = async () => undefined) {
  return Promise.all(
    WIDTHS.map(async ({ name, viewport }) => {
      const page = await browser.newPage({ viewport });
      await prepare(page);
      await page.goto(`/live/accounts?account=${account}`);
      await expect(page.getByText(/^Updated \d\d:\d\d:\d\d UTC$/)).toBeVisible();
      await expect(page.getByText(/50,000(\.0+)? USDT/).first()).toBeVisible();
      await expect(page.getByText("No fills yet. Orders that fill on the venue appear here.")).toBeVisible();
      return { name, page };
    }),
  );
}

const shot = (page: Page, name: string) => page.screenshot({ path: `${SHOTS}/${name}.png` });

/** What the second process changed: the order it filled, marked New, and the new limit. */
async function shows(page: Page, id: string, cap: RegExp, timeout: number) {
  await expect(page.getByRole("table", { name: "Fills" }).getByText(id)).toBeVisible({ timeout });
  await expect(page.getByRole("table", { name: "Fills" }).getByText("New").first()).toBeVisible();
  await expect(page.getByText(cap).first()).toBeVisible({ timeout });
}

test("a fill and a changed limit of a second process show on the open page within 65 seconds, with nothing pressed", async ({ browser }) => {
  test.setTimeout(150_000);
  const pages = await openPages(browser);
  const before = await Promise.all(pages.map(({ page }) => page.getByText(/^Updated \d/).textContent()));
  await Promise.all(pages.map(({ name, page }) => shot(page, `${name}-1-before`)));
  await buy("follow-timed-1", "0.01");
  await limit(60_000);
  await Promise.all(pages.map(({ page }) => shows(page, "follow-timed-1", /60,000(\.0+)? USDT/, 65_000)));
  for (const [index, { name, page }] of pages.entries()) {
    expect(await page.getByText(/^Updated \d/).textContent()).not.toBe(before[index]);
    // The stream of the connector cannot connect: the page says nothing of it.
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByText(/could not/i)).toHaveCount(0);
    await shot(page, `${name}-2-after-a-timed-read`);
    await page.getByRole("heading", { name: "Drift" }).scrollIntoViewIfNeeded();
    await shot(page, `${name}-2-the-new-fill`);
    await page.close();
  }
});

/** "+1,234.5 USDT": a profit as the page writes it. */
const profit = (value: string) => {
  const [whole = "", fraction] = value.replace("-", "").split(".");
  const sign = value === "0" ? "" : value.startsWith("-") ? "-" : "+";
  return `${sign}${whole.replace(/\B(?=(\d{3})+$)/g, ",")}${fraction === undefined ? "" : `.${fraction}`} USDT`;
};

test("the profit of the account and of the day are those of the command, and one that is not known says why", async ({ page, request }) => {
  const figure = (label: string) => page.getByRole("group", { name: "Profit and loss" }).locator("dl > div").filter({ hasText: label });
  const command = async () => (await answer(request, ["connectors", "account", account, "--day"])) as { totals: Record<string, string>; day: Record<string, string | null> };
  const open = async () => {
    await page.goto(`/live/accounts?account=${account}`);
    await expect(figure("Notional total")).toContainText("19,500 USDT");
  };
  // The test connector holds 0.5 BTCUSDT and 2 ETHUSDT and never moves them: with no fill they are from before the day.
  await open();
  await expect(figure("Unrealized P&L")).toContainText("+700 USDT");
  const positions = page.getByRole("table", { name: "Positions" });
  await expect(positions.getByText("+500", { exact: true })).toBeVisible();
  await expect(positions.getByText("+200", { exact: true })).toBeVisible();
  await expect(figure("Realized P&L (day)")).toContainText("0 USDT");
  await expect(figure("Day P&L")).toContainText("price of that moment is not known");
  // Bought today, as much as it holds: the day has a total, the one the command prints.
  await buy("day-btc-1", "0.5");
  await buy("day-eth-1", "2", "ETHUSDT");
  await open();
  const { day } = await command();
  expect(day.total_pnl).toMatch(/^-?\d+(\.\d+)?$/);
  await expect(figure("Day P&L").getByText(profit(day.total_pnl ?? ""), { exact: true })).toBeVisible();
  await expect(figure("Realized P&L (day)").getByText(profit(day.realized_pnl ?? ""), { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "About Day P&L" }).hover();
  await expect(page.locator("[role=tooltip]")).toHaveText(/^Trading day \d{4}-\d\d-\d\d, UTC$/);
  await figure("Day P&L").scrollIntoViewIfNeeded();
  await shot(page, "profit-of-the-day");
  // A second buy is more than it holds: then a part was held at the start, and the total is not known.
  await buy("day-btc-2", "0.5");
  await open();
  expect((await command()).day).toMatchObject({ total_pnl: null, unknown: { total_pnl: "open_at_day_start" } });
  await expect(figure("Day P&L").getByText("-", { exact: true })).toBeVisible();
  await expect(figure("Day P&L")).toContainText("price of that moment is not known");
});

/** Takes the place of `connectors watch` in the page: `window.play(event)` is the next line of its answer. */
const playback = (page: Page) =>
  page.addInitScript(() => {
    const send = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const argv = String(input).endsWith("/cli/stream") ? (JSON.parse(String(init?.body)) as { argv: string[] }).argv : [];
      if (argv[1] !== "watch") return send(input, init);
      const line = (event: unknown) => new TextEncoder().encode(`${JSON.stringify(event)}\n`);
      const body = new ReadableStream({
        start(controller) {
          controller.enqueue(line({ event: "state", state: "live" }));
          Object.assign(window, { watched: argv, play: (event: unknown) => controller.enqueue(line(event)) });
        },
      });
      return new Response(body, { status: 200 });
    };
  });
const play = (page: Page, parts: string[]) => page.evaluate((named) => (window as unknown as { play: (event: unknown) => void }).play({ event: "changed", parts: named }), parts);

test("with the events of the command they show within 5 seconds, and nothing a person is doing is disturbed", async ({ browser }) => {
  test.setTimeout(120_000);
  const pages = await openPages(browser, playback);
  for (const { page } of pages) {
    expect(await page.evaluate(() => (window as unknown as { watched: string[] }).watched)).toEqual(["connectors", "watch", account]);
  }
  await buy("follow-event-1", "0.02");
  await limit(70_000);
  await Promise.all(
    pages.map(async ({ name, page }) => {
      await page.getByRole("button", { name: `Halt account ${account}` }).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await play(page, ["orders", "account"]);
      await shows(page, "follow-event-1", /70,000(\.0+)? USDT/, 5_000);
      await expect(dialog).toBeVisible();
      expect(await dialog.evaluate((box) => box.contains(document.activeElement))).toBe(true);
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
      await shot(page, `${name}-3-after-an-event`);
    }),
  );
  // Read down to the fills, a person stays there while a new fill comes.
  await buy("follow-event-2", "0.03");
  await Promise.all(
    pages.map(async ({ page }) => {
      const row = page.getByRole("table", { name: "Fills" }).getByText("follow-event-1");
      await row.scrollIntoViewIfNeeded();
      const top = async () => (await row.boundingBox())?.y ?? Number.NaN;
      const was = await top();
      await play(page, ["orders"]);
      await shows(page, "follow-event-2", /70,000(\.0+)? USDT/, 5_000);
      // The notice and the row above it are new: the row a person reads moves by one row at most.
      expect(Math.abs((await top()) - was)).toBeLessThan(120);
    }),
  );
  // The server does not answer: the last values stay with their time.
  await Promise.all(
    pages.map(async ({ name, page }) => {
      await page.route("**/api/v1/cli", (route) => route.abort());
      await page.waitForTimeout(2_000);
      await play(page, ["orders", "account"]);
      const line = page.getByText(/^Could not update\. Showing \d\d:\d\d:\d\d UTC$/);
      await expect(line).toBeAttached({ timeout: 5_000 });
      await line.scrollIntoViewIfNeeded();
      await expect(page.getByText(/^Updated \d/)).toHaveCount(0);
      await expect(page.getByRole("table", { name: "Fills" }).getByText("follow-event-2")).toBeAttached();
      await shot(page, `${name}-4-could-not-update`);
      await page.close();
    }),
  );
});

test("a phone's width has no account page: the address opens Chat, and nothing follows the account", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const commands: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/cli") && request.method() === "POST") commands.push(((request.postDataJSON() as { argv?: string[] } | null)?.argv ?? []).join(" "));
  });
  await page.goto(`/live/accounts?account=${account}`);
  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.getByRole("heading", { name: "Chat", level: 1 })).toBeVisible();
  await page.waitForTimeout(1_000);
  expect(commands.filter((argv) => argv.includes(account))).toEqual([]);
  await page.close();
});
