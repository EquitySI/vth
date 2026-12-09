import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// `make web-e2e` seeds this bot with the fake claude harness; the fake answers with the prompt word it got.
const BOT = process.env.VT_E2E_BOT ?? "analyst-e2e";

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample", "--bars", "240"]);
  await cli(request, ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json"]);
});

async function data<T>(request: APIRequestContext, argv: string[]): Promise<T> {
  const body = await (await cli(request, argv)).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

async function latestRun(request: APIRequestContext): Promise<string> {
  const out = await data<{ items: { id: string }[] }>(request, ["runs", "list", "--alpha", "sample_momentum", "--page-size", "1"]);
  return out.items[0]!.id;
}

/** Opens the dock on the test bot from the "Bots" section of the sidebar and waits for its Home. A press on a bot opens its
 * page as well; `stay` goes back to the page the test was on, with the dock left on the bot. */
async function openBot(page: Page, stay = false) {
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: new RegExp(BOT.split("-")[0]!, "i") }).first().click();
  if (stay) await page.goBack();
  const dock = page.getByTestId("bot-dock");
  await expect(dock.getByRole("combobox", { name: "Session" }).locator("option").first()).toHaveText("Home");
  await expect(dock.getByLabel("Message to the bot")).toBeEnabled();
  return dock;
}

test("renew Home: the old Home goes to History, Home cannot be deleted", async ({ page, request }) => {
  await page.goto("/");
  const dock = await openBot(page);

  await dock.getByLabel("Message to the bot").fill("hello");
  await dock.getByRole("button", { name: "Send" }).click();
  await expect(dock.getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
  await expect(dock.getByRole("button", { name: "Send" })).toBeVisible();

  page.once("dialog", (d) => void d.accept());
  await dock.getByRole("button", { name: "Renew Home" }).click();

  // the feed is empty, and the old Home is listed under History with its message
  const picker = dock.getByRole("combobox", { name: "Session" });
  await expect(picker.locator("optgroup[label='History'] option")).toHaveCount(1);
  await expect(picker.locator("optgroup[label='History'] option").first()).toContainText("Home until");
  await expect(dock.getByText("echo:", { exact: false })).toHaveCount(0);
  const old = await picker.locator("optgroup[label='History'] option").first().getAttribute("value");
  await picker.selectOption(old!);
  await expect(dock.getByText("hello").first()).toBeVisible();

  const list = await data<{ items: { id: string; home: boolean }[] }>(request, ["chat", "sessions", "list", "--bot", BOT]);
  const homes = list.items.filter((s) => s.home);
  expect(homes).toHaveLength(1);

  // the current Home is never deleted; the old one is a normal session
  const refused = await (await cli(request, ["chat", "sessions", "delete", homes[0]!.id])).json();
  expect(refused.ok).toBe(false);
  expect(refused.error.code).toBe("BOT_FORBIDDEN");
  const removed = await (await cli(request, ["chat", "sessions", "delete", old!])).json();
  expect(removed.ok).toBe(true);
});

test("ask from an alpha page: the page goes as context, the typed text stays as typed", async ({ page, request }) => {
  const run = await latestRun(request);
  const url = `/alphas/sample_momentum?run=${run}`;
  await page.goto(url);
  // Studio reads the run from the address
  await expect(page).toHaveURL(url);
  await expect(page.getByRole("button", { name: "Copy address" })).toBeVisible();
  const dock = await openBot(page, true);
  await expect(page).toHaveURL(url);
  await expect(dock.getByTestId("dock-context-line")).toContainText(`Context: ${url}`);

  const question = "What does this alpha do?";
  await dock.getByLabel("Message to the bot").fill(question);
  await dock.getByRole("button", { name: "Send" }).click();

  const card = dock.getByTestId("context-card");
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(card).toContainText(`page: ${url}`);
  await expect(card).toContainText("alpha: sample_momentum");
  await expect(card).toContainText("run:");
  await expect(dock.getByText(question).first()).toBeVisible();

  // what is stored: the typed text, the block beside it, and a reply that echoes the prompt word
  const home = await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", BOT]);
  const shown = await data<{ messages: { role: string; content: string; context: { text: string } | null }[] }>(request, ["chat", "sessions", "show", home.session.id]);
  const user = shown.messages.find((m) => m.role === "user" && m.content === question);
  expect(user, "the user message is the typed text").toBeTruthy();
  expect(user!.context?.text).toContain(`url: ${url}`);
  const reply = shown.messages.filter((m) => m.role === "assistant").at(-1)!;
  expect(reply.content).toContain("<vth-page-context>");
  expect(reply.content).toContain(`url: ${url}`);
});

test("the switch sends no page context", async ({ page, request }) => {
  await page.goto("/alphas/sample_momentum");
  const dock = await openBot(page);
  await dock.getByRole("switch", { name: "Send page context" }).uncheck();
  await expect(dock.getByTestId("dock-context-line")).toContainText("Page context is off");
  // Home is shared with the other scenarios, so count the cards that are already there.
  const before = await dock.getByTestId("context-card").count();
  await dock.getByLabel("Message to the bot").fill("no context please");
  await dock.getByRole("button", { name: "Send" }).click();
  await expect(dock.getByText("no context please").first()).toBeVisible();
  await expect(dock.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
  await expect(dock.getByTestId("context-card")).toHaveCount(before);
  const home = await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", BOT]);
  const shown = await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", home.session.id]);
  const reply = shown.messages.filter((m) => m.role === "assistant").at(-1)!;
  expect(reply.content).not.toContain("<vth-page-context>");
});
