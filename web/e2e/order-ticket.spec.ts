import { type APIRequestContext, type Browser, type Page, expect, test } from "@playwright/test";
import { appendFileSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { type Lang } from "../src/i18n/lang";
import { translate } from "../src/i18n/translate";
import { cli } from "./cli";

// The order ticket shows what became of an order (Spec 16 sections 18.20 and 18.41), against a real server and the bundled
// `fake` connector: no network, no money, every value made up. The fake venue keeps its book in a file of the home, so the
// test plays the venue there. Screenshots go to `test-results/order-ticket/`.

const SHOTS = "test-results/order-ticket";
/** High enough for the whole ticket: a screen that scrolls would be cut in its picture. */
const WIDTHS = [
  { name: "1400", width: 1400, height: 1800 },
  { name: "1024", width: 1024, height: 1800 },
];
const LANGS: Lang[] = ["en", "vi"];
const ID = /^ui-\d{8}-[0-9a-f]{12}-1$/;

let home = "";
/** The account of the test: each has its own, because the journal of a removed account stays. */
let name = "";
let key = "";

async function answer(request: APIRequestContext, argv: string[], stdin: string | null = null) {
  const envelope = await (await request.post("/api/v1/cli", { data: { argv, stdin } })).json();
  expect(envelope.ok, JSON.stringify(envelope.error)).toBe(true);
  return envelope.data;
}

test.beforeEach(async ({ request }) => {
  home = (await answer(request, ["config", "show"])).home;
  name = `ticket${test.info().line}${test.info().title.endsWith("vi") ? "vi" : ""}`;
  key = `fake:${name}`;
  await cli(request, ["connectors", "remove", key, "--yes"]);
  await answer(request, ["connectors", "add", "fake", "--account", name, "--env", "sandbox", "--fields-file", "-"], JSON.stringify({ api_key: "made-up", api_secret: "made-up" }));
  await answer(request, ["connectors", "auth", key]);
  await answer(request, ["connectors", "enable", key, "--max-order-value=1000", "--caps-currency=USDT"]);
});

test.afterEach(async ({ request }) => {
  await cli(request, ["connectors", "remove", key, "--yes"]);
});

const file = (suffix: string) => join(home, "connectors", `fake-${name}${suffix}`);

/** The venue fills the order: its book gets the fill, as a counterparty would make it. */
function fillAtVenue(id: string) {
  const path = file(".fake.json");
  const book = JSON.parse(readFileSync(path, "utf-8"));
  const order = book.orders[id];
  const at = new Date().toISOString();
  book.sequence += 1;
  book.orders[id] = { ...order, filled_qty: order.qty, avg_fill_price: order.limit_price, status: "FILLED", updated_at: at };
  book.fills.push({ fill_id: `made-up-${book.sequence}`, client_order_id: id, symbol: order.symbol, side: order.side, qty: order.qty, price: order.limit_price, fee: "0", fee_currency: "USDT", at });
  writeFileSync(`${path}.new`, JSON.stringify(book));
  renameSync(`${path}.new`, path);
}

async function openTicket(browser: Browser, lang: Lang = "en") {
  const page = await browser.newPage({ viewport: WIDTHS[0] });
  await page.addInitScript((value) => localStorage.setItem("vt-locale", value), lang);
  await page.goto(`/live/accounts?account=${key}&ticket=1`);
  const t = (text: string) => translate(text, lang);
  await page.getByLabel(t("Symbol"), { exact: true }).fill("BTCUSDT");
  await page.getByLabel(t("Quantity"), { exact: true }).fill("0.001");
  await page.getByLabel(t("Limit price"), { exact: true }).fill("30000.00");
  const id = await page.getByLabel(t("Client order id"), { exact: true }).inputValue();
  expect(id).toMatch(ID);
  return { page, t, id };
}

type Ticket = Awaited<ReturnType<typeof openTicket>>;
async function press({ page, t }: Ticket) {
  await page.getByRole("button", { name: t("Run dry run") }).click();
  await page.getByRole("button", { name: t("Submit order") }).click();
  await page.getByRole("dialog").getByRole("button", { name: t("Send test order") }).click();
}
async function send(ticket: Ticket) {
  const { page, t } = ticket;
  await press(ticket);
  await expect(page.getByText(t("Test order sent"), { exact: true })).toBeVisible();
}

/** Every real send and every cancel of the page reaches vth and is done there, and its answer is lost on the way back. */
async function loseAnswers(page: Page) {
  const lost: string[] = [];
  await page.route("**/api/v1/cli", async (route) => {
    const { argv } = route.request().postDataJSON() as { argv: string[] };
    const what = argv.includes("--live") ? "send" : argv[1] === "cancel" ? "cancel" : null;
    if (what === null) return route.continue();
    lost.push(what);
    await route.fetch();
    await route.abort("connectionreset");
  });
  return lost;
}

/** The screen at each width, without the frame of the app around it: the frame names the computer. */
async function shots(page: Page, shot: string) {
  for (const { name: width, ...viewport } of WIDTHS) {
    await page.setViewportSize(viewport);
    await page.getByRole("main").last().screenshot({ path: `${SHOTS}/${shot}-${width}.png` });
  }
  await page.setViewportSize({ width: 1400, height: 1800 });
}

for (const lang of LANGS) {
  test(`an order that fills leaves the open orders of the ticket within 15 seconds without a reload, in ${lang}`, async ({ browser }) => {
    const ticket = await openTicket(browser, lang);
    const { page, t, id } = ticket;
    let loads = 0;
    page.on("load", () => (loads += 1));
    await send(ticket);
    const open = page.getByRole("table", { name: t("Open orders") }).last();
    await expect(open.getByText(id)).toBeVisible();
    await shots(page, `${lang}-1-open`);
    await page.waitForTimeout(1_000);
    fillAtVenue(id);
    await expect(page.getByText(t("No longer open."), { exact: true })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("table", { name: t("Open orders") }).getByText(id)).toHaveCount(0, { timeout: 1_000 });
    await shots(page, `${lang}-2-no-longer-open`);
    expect(loads).toBe(0);

    // Orders has read the fills: it says what the ticket does not.
    await page.getByRole("link", { name: t("See Orders for the result.") }).click();
    const row = page.getByRole("table", { name: t("Orders") }).getByRole("row").filter({ hasText: "BTCUSDT" });
    await expect(row).toHaveCount(1);
    await expect(row.getByText(t("Filled"), { exact: true })).toBeVisible();
    await page.close();
  });

  test(`Orders shows an order without a result and not to send it again, in ${lang}`, async ({ browser }) => {
    // The line that vth writes right before the venue gets the order. vth ended before the answer came: no audit row.
    const id = "ui-20261230-0123456789ab-1";
    const request = { client_order_id: id, symbol: "BTCUSDT", side: "BUY", type: "LIMIT", qty: "0.001", limit_price: "30000.00", tif: "DAY", reduce_only: false };
    appendFileSync(file(".sends.jsonl"), `${JSON.stringify({ v: 1, client_order_id: id, at: new Date().toISOString(), order_value: "30.00000", request })}\n`, { mode: 0o600 });
    const page = await browser.newPage({ viewport: WIDTHS[0] });
    await page.addInitScript((value) => localStorage.setItem("vt-locale", value), lang);
    await page.goto(`/trading/orders?account=${key}`);
    const t = (text: string) => translate(text, lang);
    await expect(page.getByText(t("vth asks the venue. Do not send it again."))).toBeVisible();
    const row = page.getByRole("table", { name: t("Orders") }).getByRole("row").filter({ hasText: "BTCUSDT" });
    await expect(row).toHaveCount(1);
    await expect(row.getByText(t("Result unknown"), { exact: true })).toBeVisible();
    await shots(page, `${lang}-3-result-unknown`);
    await page.close();
  });

  test(`a send and a cancel whose answers are lost are never called refused, in ${lang}`, async ({ browser, request }) => {
    const other = { client_order_id: "ui-20261230-0123456789ab-7", symbol: "ETHUSDT", side: "BUY", type: "LIMIT", qty: "0.01", limit_price: "2000.00", tif: "DAY" };
    await answer(request, ["connectors", "submit", key, "--order", "-", "--live"], JSON.stringify(other));
    const ticket = await openTicket(browser, lang);
    const { page, t, id } = ticket;
    const lost = await loseAnswers(page);
    const notice = (title: string) => page.getByRole("status").filter({ hasText: t(title) });
    const open = page.getByRole("table", { name: t("Open orders") }).last();

    await press(ticket);
    await expect(notice("Result unknown")).toContainText(t("The order may be at the venue. Look at Orders before you send again."));
    await expect(page.getByText(lang === "en" ? /refused/i : /từ chối/i)).toHaveCount(0);
    await expect(page.getByLabel(t("Client order id"), { exact: true })).toHaveValue(id);
    await expect(open.getByText(id)).toBeVisible({ timeout: 15_000 }); // it is at the venue: "refused" would have been wrong
    await shots(page, `${lang}-4-lost-send`);

    await open.getByRole("row").filter({ hasText: other.client_order_id }).getByRole("button").click();
    await page.getByRole("dialog").getByRole("button", { name: t("Cancel order") }).click();
    const cancel = notice("The result of the cancel is not known");
    await expect(cancel).toContainText(t("The order may still be open at the venue."));
    await expect(cancel.getByText(t("No longer open."), { exact: true })).toBeVisible({ timeout: 15_000 });
    await shots(page, `${lang}-5-lost-cancel`);

    // Orders has the order whose answer was lost, and follows the same rule for a cancel.
    await page.goto(`/trading/orders?account=${key}&symbol=${id}`);
    const row = page.getByRole("table", { name: t("Orders") }).getByRole("row").filter({ hasText: "BTCUSDT" });
    await expect(row.getByText(t("Open"), { exact: true })).toBeVisible();
    await row.getByRole("button", { name: t(`Actions of ${key}/${id}`) }).click();
    await page.getByRole("menuitem", { name: t("Cancel order") }).click();
    await page.getByRole("dialog").getByRole("button", { name: t("Cancel order") }).click();
    await expect(notice("The result of the cancel is not known")).toContainText(t("The order may still be open at the venue."));
    await expect(row.getByText(t("Canceled"), { exact: true })).toBeVisible();
    await shots(page, `${lang}-6-orders-lost-cancel`);
    expect(lost).toEqual(["send", "cancel", "cancel"]);
    await page.close();
  });
}

test("two tickets opened together send two orders with two ids", async ({ browser, request }) => {
  const tickets = await Promise.all([openTicket(browser), openTicket(browser)]);
  for (const ticket of tickets) await send(ticket);
  const ids = tickets.map(({ id }) => id).sort();
  expect(new Set(ids).size).toBe(2);
  const { open_orders: open } = (await answer(request, ["connectors", "orders", key, "--open"])) as { open_orders: { client_order_id: string }[] };
  expect(open.map((order) => order.client_order_id).sort()).toEqual(ids);
  await Promise.all(tickets.map(({ page }) => page.close()));
});
