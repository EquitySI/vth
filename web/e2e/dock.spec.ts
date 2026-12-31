import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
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
  await expect(dock.getByRole("combobox", { name: "Session" })).toContainText("Home");
  await expect(dock.getByLabel("Message", { exact: true })).toBeEnabled();
  return dock;
}

/** Whether the open page goes with the next message, in the dock's composer. */
const pageSwitch = (dock: Locator) => dock.getByRole("switch", { name: "Page context" });

/** "high" as the Effort row writes it: "High". */
const capital = (word: string) => `${word.charAt(0).toUpperCase()}${word.slice(1)}`;

/** Picks a harness in the dock's harness menu. */
async function switchHarness(page: Page, harness: string) {
  await page.getByTestId("bot-dock").getByRole("button", { name: /^Harness: / }).click();
  await page.getByRole("menu", { name: "Switch harness for this chat" }).getByRole("menuitemradio", { name: new RegExp(harness, "i") }).click();
}

/** Sends "hello" in the dock and waits for the fake harness's reply. */
async function say(dock: Locator) {
  await dock.getByLabel("Message", { exact: true }).fill("hello");
  await dock.getByRole("button", { name: "Send" }).click();
  await expect(dock.getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
  await expect(dock.getByRole("button", { name: "Send" })).toBeVisible();
}

/** The dock has followed the agent to a Home with nothing in it. */
async function expectNewHome(dock: Locator) {
  await expect(dock.getByText(/^Ready to chat with /)).toBeVisible();
  await expect(dock.getByRole("combobox", { name: "Session" })).toContainText("Home");
  await expect(dock.getByText("echo:", { exact: false })).toHaveCount(0);
}

// The dock reads a session again after each reply. The renewal is told to it all the same: right after the reply, when that
// read is still on its way, and 3 seconds later, when it is long over.
for (const [when, pause] of [["right after the reply", 0], ["3 seconds after the reply", 3_000]] as const) {
  test(`renew Home ${when}: the old Home goes to History, Home cannot be deleted`, async ({ page, request }) => {
    await page.goto("/");
    const dock = await openBot(page);

    await say(dock);
    await dock.getByLabel("Message", { exact: true }).fill("a draft");
    await page.waitForTimeout(pause);

    // Home is renewed from the agent's page (its New session menu), after asking; the dock follows and keeps the draft.
    await page.getByRole("main").getByRole("button", { name: "New session" }).click();
    await page.getByRole("menuitem", { name: /Renew Home session/ }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Renew Home" }).click();
    await expect(page.getByText("Home renewed", { exact: true })).toBeVisible();

    // the feed is empty, and the old Home is listed under History with its message
    await expectNewHome(dock);
    await expect(dock.getByLabel("Message", { exact: true })).toHaveValue("a draft");
    const listed = await data<{ items: { id: string; title: string; home: boolean; home_until: string | null }[] }>(request, ["chat", "sessions", "list", "--bot", BOT]);
    const history = listed.items.filter((s) => s.home_until !== null);
    expect(history).toHaveLength(1);
    const old = history[0]!.id;
    await dock.getByRole("combobox", { name: "Session" }).click();
    const sessions = page.getByRole("listbox", { name: "Session" });
    await sessions.locator(`[data-value="${old}"]`).click();
    await expect(dock.getByText("hello").first()).toBeVisible();

    const list = await data<{ items: { id: string; home: boolean }[] }>(request, ["chat", "sessions", "list", "--bot", BOT]);
    const homes = list.items.filter((s) => s.home);
    expect(homes).toHaveLength(1);

    // the current Home is never deleted; the old one is a normal session
    const refused = await (await cli(request, ["chat", "sessions", "delete", homes[0]!.id])).json();
    expect(refused.ok).toBe(false);
    expect(refused.error.code).toBe("BOT_FORBIDDEN");
    const removed = await (await cli(request, ["chat", "sessions", "delete", old])).json();
    expect(removed.ok).toBe(true);
  });
}

test("renew Home on the list of agents and on the Chat page: the dock shows the new Home", async ({ page, request }) => {
  const homeId = async () => (await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", BOT])).session.id;
  await page.goto("/agents");
  const dock = await openBot(page, true);
  const first = await homeId();
  await say(dock);
  await page.getByRole("button", { name: `Actions of ${BOT}` }).click();
  await page.getByRole("menuitem", { name: /New session/ }).click();
  await page.getByRole("dialog").getByRole("menuitem", { name: /Renew Home session/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Renew Home" }).click();
  await expectNewHome(dock);

  // The Chat page covers the dock: it is back, with the new Home, on the page before.
  await say(dock);
  const second = await homeId();
  await dock.getByRole("button", { name: "Open in Chat" }).click();
  await expect(page).toHaveURL(new RegExp(`/chat\\?session=${second}`));
  await page.getByRole("button", { name: "Chat actions" }).click();
  await page.getByRole("menuitem", { name: /Renew Home/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Renew Home" }).click();
  await expect(page).not.toHaveURL(new RegExp(second));
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Agents", exact: true }).click();
  await expectNewHome(dock);
  for (const old of [first, second]) await data(request, ["chat", "sessions", "delete", old]);
});

test("ask from an alpha page: the page goes as context, the typed text stays as typed", async ({ page, request }) => {
  const run = await latestRun(request);
  const url = `/research/alphas/sample_momentum?run=${run}`;
  await page.goto(url);
  // Studio reads the run from the address
  await expect(page).toHaveURL(url);
  await expect(page.getByRole("button", { name: "Copy address" })).toBeVisible();
  const dock = await openBot(page, true);
  await expect(page).toHaveURL(url);
  await expect(pageSwitch(dock)).toHaveAttribute("title", `Page context: ${url}`);
  await expect(pageSwitch(dock)).toHaveAttribute("aria-checked", "true");

  const question = "What does this alpha do?";
  await dock.getByLabel("Message", { exact: true }).fill(question);
  await dock.getByRole("button", { name: "Send" }).click();

  // the message shows the typed text; the page went in the background and is not printed in it
  const mine = dock.getByRole("article", { name: /^You,/ }).filter({ hasText: question });
  await expect(mine).toBeVisible();
  await expect(mine.getByText(url, { exact: false })).toHaveCount(0);
  await expect(dock.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });

  // what is stored: the typed text, the block beside it, and a reply that echoes the prompt word
  const home = await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", BOT]);
  const shown = await data<{ messages: { role: string; content: string; context: { text: string } | null }[] }>(request, ["chat", "sessions", "show", home.session.id]);
  const user = shown.messages.find((m) => m.role === "user" && m.content === question);
  expect(user, "the user message is the typed text").toBeTruthy();
  expect(user!.context?.text).toContain(`url: ${url}`);
  expect(user!.context?.text).toContain("alpha: sample_momentum");
  expect(user!.context?.text).toMatch(/run: /);
  const reply = shown.messages.filter((m) => m.role === "assistant").at(-1)!;
  expect(reply.content).toContain("<vth-page-context>");
  expect(reply.content).toContain(`url: ${url}`);
});

test("the switch sends no page context", async ({ page, request }) => {
  await page.goto("/research/alphas/sample_momentum");
  const dock = await openBot(page);
  await pageSwitch(dock).click();
  await expect(pageSwitch(dock)).toHaveAttribute("aria-checked", "false");
  await dock.getByLabel("Message", { exact: true }).fill("no context please");
  await dock.getByRole("button", { name: "Send" }).click();
  await expect(dock.getByText("no context please").first()).toBeVisible();
  await expect(dock.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
  const home = await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", BOT]);
  const shown = await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", home.session.id]);
  const reply = shown.messages.filter((m) => m.role === "assistant").at(-1)!;
  expect(reply.content).not.toContain("<vth-page-context>");
});

test("the Agent Dock has the model popover too, and its turn carries the level picked", async ({ page, request }) => {
  const levels = (await data<{ items: string[] }>(request, ["chat", "reasoning", "claude"])).items;
  const level = levels[1]!;
  await page.goto("/");
  const dock = await openBot(page);
  const chip = dock.getByTitle("Model and reasoning level");
  await chip.click();
  const popup = page.getByRole("dialog", { name: "Model and reasoning level" });
  await expect(popup.getByRole("radio")).toHaveCount(levels.length + 1);
  for (const l of levels) await expect(popup.getByRole("radio", { name: capital(l), exact: true })).toBeVisible();
  await popup.getByRole("radio", { name: capital(level), exact: true }).click();
  await expect(chip).toContainText(capital(level));

  await dock.getByLabel("Message", { exact: true }).fill("dock with a level");
  const [sent] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith("/api/v1/cli/stream") && (r.postDataJSON() as { argv: string[] }).argv[1] === "send"),
    dock.getByRole("button", { name: "Send" }).click(),
  ]);
  const argv = (sent.postDataJSON() as { argv: string[] }).argv;
  expect(argv.filter((a) => a === "--reasoning")).toHaveLength(1);
  expect(argv[argv.indexOf("--reasoning") + 1]).toBe(level);
  await expect(dock.getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
});

test("the Agent Dock says that a new harness does not see the earlier messages", async ({ page, request }) => {
  const other = "devin";
  await data(request, ["chat", "harnesses", "set", other, "--enable"]);
  try {
    await page.goto("/");
    const dock = await openBot(page);
    // Home has a message to hide: send one if no scenario before this one did
    await dock.getByLabel("Message", { exact: true }).fill("a question for the notice");
    await dock.getByRole("button", { name: "Send" }).click();
    await expect(dock.getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
    await expect(dock.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });

    const notice = dock.getByText(/does not see the earlier messages of this chat\./);
    await expect(notice).toHaveCount(0);
    await switchHarness(page, other);
    await expect(notice).toHaveText(new RegExp(`^Harness switched to ${other}\\. It does not see`, "i"));
    // this harness has no levels to pick
    await dock.getByTitle("Model and reasoning level").click();
    await expect(page.getByRole("dialog", { name: "Model and reasoning level" }).getByRole("radio")).toHaveCount(0);
    await page.keyboard.press("Escape");
    // back to the harness of the last turn: its row says only that it switched
    await switchHarness(page, "claude");
    await expect(dock.getByText(/^Harness switched to Claude[^.]*$/i)).toBeVisible();
    await expect(notice).toHaveCount(1);
  } finally {
    await data(request, ["chat", "harnesses", "set", other, "--disable"]);
  }
});

// QA-05 N-09: a turn that failed is stored as the server's marker ("The reply failed. Harness 'agy' exited with code 3.": its own
// sentence, never the harness's text). The fake harness of this run cannot fail, so the failure is given to the page twice: the
// stream of the first send ends in the error the server would send, and after the reload the read of the Home session ends with the
// stored marker. Everything else is the real server, and Send again runs a real turn.
test("Agent Dock: a failed turn after a reload shows the failure row with Retry, which sends the message before the marker once", async ({ page, request }) => {
  const asked = "dock fails [[crash]]";
  const marker = "The reply failed. Harness 'claude' exited with code 3.";
  const home = (await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", BOT])).session.id;
  let failing = true;
  let reloaded = false;
  const sends: string[][] = [];
  await page.route("**/api/v1/cli/stream", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv[1] !== "send") return route.continue();
    sends.push(argv);
    if (!failing) return route.continue();
    const error = { code: "HARNESS", message: "Harness 'claude' exited with code 3: fake harness crashed" };
    // the turn's rows stream before the error, as the harness made them: a thought and two tool calls, one failed
    const at = "2026-12-12T08:00:00Z";
    const rows = [
      { event: "reasoning", item: { id: "1", kind: "reasoning", at, text: "Checking the last run" } },
      { event: "tool", item: { id: "2", kind: "tool", at, name: "Bash", input: "vth runs list", state: "done", output: "3 runs" } },
      { event: "tool", item: { id: "3", kind: "tool", at, name: "Read", input: "alphas/mom.py", state: "failed", output: "no such file" } },
    ];
    const events = [{ event: "start", call_id: "c_fail" }, ...rows, { event: "error", ok: false, schema: "vt.error.v1", error }];
    return route.fulfill({ contentType: "application/x-ndjson", body: events.map((e) => JSON.stringify(e)).join("\n") + "\n" });
  });
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (!failing || argv.slice(0, 3).join(" ") !== "chat sessions show" || !argv.includes(home)) return route.continue();
    const real = await route.fetch();
    const body = await real.json();
    const stored = (n: number, role: string, content: string) => ({ id: `m_stored_${n}`, session_id: home, role, content, created_at: "2026-12-12T08:00:00Z", harness: "claude", model: null, context: null });
    body.data.messages = reloaded ? [stored(1, "user", asked), stored(2, "assistant", marker)] : [];
    return route.fulfill({ response: real, json: body });
  });

  await page.goto("/");
  let dock = await openBot(page);
  await dock.getByLabel("Message", { exact: true }).fill(asked);
  await dock.getByRole("button", { name: "Send" }).click();
  // live: the failure row with the turn's own error, Retry and Switch harness
  const live = dock.getByRole("group", { name: "The reply failed" });
  await expect(live).toContainText("fake harness crashed");
  await expect(live.getByRole("button", { name: "Retry" })).toBeVisible();
  await expect(live.getByRole("button", { name: "Switch harness" })).toBeVisible();
  // the rows of the turn stay above it: the thought, and the two calls folded with the failed one counted
  await expect(dock.getByRole("button", { name: /Thought/ })).toBeVisible();
  await expect(dock.getByRole("button", { name: /2 tool calls/ })).toContainText("1 failed");

  reloaded = true;
  await page.reload();
  dock = await openBot(page);
  const notice = dock.getByRole("group", { name: "The reply failed" });
  await expect(notice).toContainText("Harness 'claude' exited with code 3.");
  await expect(dock.getByText(marker)).toHaveCount(0);
  await expect(dock.getByText(asked)).toHaveCount(1);
  if (process.env.VT_SHOTS) await page.screenshot({ path: `${process.env.VT_SHOTS}/dock-failed-turn-after-reload.png` });

  failing = false;
  sends.length = 0;
  await notice.getByRole("button", { name: "Retry" }).dblclick();
  await expect.poll(async () => (await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", home])).messages.map((m) => `${m.role}: ${m.content}`).slice(-2), { timeout: 30_000 }).toEqual([`user: ${asked}`, `assistant: echo: ${asked}`]);
  expect(sends).toHaveLength(1);
  expect(sends[0]!.slice(-3)).toEqual(["--", home, asked]);
  await expect(dock.getByRole("group", { name: "The reply failed" })).toHaveCount(0);
});
