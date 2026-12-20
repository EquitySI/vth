import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// `make web-e2e` seeds this bot with the fake claude harness; the fake answers with "echo:" and the prompt word it got.
const BOT = process.env.VT_E2E_BOT ?? "analyst-e2e";

async function data<T>(request: APIRequestContext, argv: string[]): Promise<T> {
  const body = await (await cli(request, argv)).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

/** A chat of the test bot that only this test uses. */
async function newChat(request: APIRequestContext, title = "New chat"): Promise<string> {
  const made = await data<{ id: string }>(request, ["chat", "sessions", "new", "--bot", BOT, "--title", title]);
  return made.id;
}

/** The Chat page itself; the Bot Dock beside it has a message box of its own. */
const chat = (page: Page) => page.locator("main");

test("send in Chat: the reply streams in and the chat stores both messages", async ({ page, request }) => {
  const id = await newChat(request);
  await page.goto(`/chat?session=${id}`);
  await expect(chat(page).getByLabel("Message", { exact: true })).toBeEnabled();

  const text = "ping from chat";
  await chat(page).getByLabel("Message", { exact: true }).fill(text);
  await chat(page).getByRole("button", { name: "Send" }).click();
  await expect(chat(page).getByText(text).first()).toBeVisible();
  await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
  // the turn is over: Send is back and the box is empty
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
  await expect(chat(page).getByLabel("Message", { exact: true })).toHaveValue("");

  const shown = await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", id]);
  expect(shown.messages.map((m) => m.role)).toEqual(["user", "assistant"]);
  expect(shown.messages[0]!.content).toBe(text);
  expect(shown.messages[1]!.content).toContain("echo:");
});

test("Chat lists the conversations and shows the one in the address", async ({ page, request }) => {
  const id = await newChat(request, "Overnight check");
  await page.goto(`/chat?session=${id}`);
  await expect(chat(page).getByRole("tab", { name: "Overnight check" })).toHaveAttribute("aria-selected", "true");
  await expect(chat(page).getByText(/^Ask Analyst e2e$/)).toBeVisible();
  // the line under the composer names the harness and the model that answer
  await expect(chat(page).getByRole("combobox", { name: "Harness and model" })).toContainText("claude");
});

test("the Bot Dock sends and streams, hides with Ctrl+Shift+D and opens its session in Chat", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: new RegExp(BOT.split("-")[0]!, "i") }).first().click();
  const dock = page.getByTestId("bot-dock");
  await expect(dock.getByRole("combobox", { name: "Session" })).toContainText("Home");

  const text = "ping from the dock";
  await dock.getByLabel("Message", { exact: true }).fill(text);
  await dock.getByRole("button", { name: "Send" }).click();
  await expect(dock.getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });

  await page.keyboard.press("Control+Shift+D");
  await expect(dock).toBeHidden();
  await page.keyboard.press("Control+Shift+D");
  await expect(dock).toBeVisible();
  await expect(dock.getByText(text).first()).toBeVisible();

  await dock.getByRole("button", { name: "Open in Chat" }).click();
  await expect(page).toHaveURL(/\/chat\?session=s_/);
  await expect(chat(page).getByText(text).first()).toBeVisible();
  await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible();
});

const LOCALES = [
  { locale: "en", send: "Send", message: "Message", dock: "Open Bot Dock" },
  { locale: "vi", send: "Gửi", message: "Tin nhắn", dock: "Mở Bot Dock" },
] as const;

for (const { locale, send, message, dock } of LOCALES) {
  test(`phone width (${locale}): a real click on Send sends, and the Open Bot Dock button stays clear of the composer`, async ({ page, request }) => {
    const id = await newChat(request, `Phone ${locale}`);
    await page.addInitScript((value) => localStorage.setItem("vt-locale", value), locale);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/chat?session=${id}`);
    const box = chat(page).getByRole("textbox", { name: message, exact: true });
    await expect(box).toBeEnabled();

    const text = `phone ping ${locale}`;
    await box.fill(text);
    // The button of the dock is on the page and does not overlap the composer (the message box with its tools and Send).
    const open = page.getByRole("button", { name: dock });
    await expect(open).toBeVisible();
    const composer = await chat(page).getByRole("button", { name: send }).evaluate((button) => {
      const area = button.closest("div")?.parentElement?.getBoundingClientRect();
      return area ? { x: area.x, y: area.y, w: area.width, h: area.height } : null;
    });
    expect(composer).not.toBeNull();
    const button = (await open.boundingBox())!;
    const overlaps = button.x < composer!.x + composer!.w && button.x + button.width > composer!.x && button.y < composer!.y + composer!.h && button.y + button.height > composer!.y;
    expect(overlaps, "the Open Bot Dock button covers the composer").toBe(false);

    // A real click, not Enter and not forced: Playwright refuses it when another element receives the pointer.
    await chat(page).getByRole("button", { name: send }).click();
    await expect(chat(page).getByText(text).first()).toBeVisible();
    await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
    const shown = await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", id]);
    expect(shown.messages.map((m) => m.role)).toEqual(["user", "assistant"]);

    // The first and the last message of a chat with several: the button covers neither bubble nor any text of the page (QA-05 N-01).
    await box.fill(`${text} again`);
    await chat(page).getByRole("button", { name: send }).click();
    await expect(chat(page).getByText(`${text} again`).first()).toBeVisible();
    await expect(chat(page).getByText("echo:", { exact: false })).toHaveCount(2, { timeout: 30_000 });
    const gutter = (await open.boundingBox())!;
    for (const bubble of [chat(page).getByText(text, { exact: true }), chat(page).getByText(`${text} again`, { exact: true }), chat(page).getByText("echo:", { exact: false }).first(), chat(page).getByText("echo:", { exact: false }).last()]) {
      expect(intersects(gutter, (await bubble.boundingBox())!), "the Open Bot Dock button covers a message").toBe(false);
    }
    expect(await textUnder(page, gutter), "text under the Open Bot Dock button").toEqual([]);

    // And the dock is still reachable: the button opens it.
    await open.click();
    await expect(page.getByTestId("bot-dock")).toBeVisible();
  });
}

type Box = { x: number; y: number; width: number; height: number };
const intersects = (a: Box, b: Box) => a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;

/** The visible text of the page that lies under `box` (the lines of every text node that a rectangle of it touches). */
async function textUnder(page: Page, box: Box): Promise<string[]> {
  return page.evaluate((b) => {
    const found: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = node.textContent?.trim() ?? "";
      const element = node.parentElement;
      if (!text || !element || element.closest("button, [aria-hidden=true]") || getComputedStyle(element).visibility === "hidden") continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      for (const r of Array.from(range.getClientRects())) {
        if (r.width > 0 && r.x < b.x + b.width && r.x + r.width > b.x && r.y < b.y + b.height && r.y + r.height > b.y) found.push(text.slice(0, 40));
      }
    }
    return found;
  }, box);
}

// The phone pages with text at the bottom right under the old floating button: it is not drawn there (the top bar has the Agent Dock button).
for (const [name, address] of [["New alpha", "/research/alphas/new"], ["Settings", "/settings"], ["Download data", "/research/datasets/download"]] as const) {
  test(`phone width: ${name} has no Open Bot Dock button over its text, and the top bar button opens the dock`, async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(address);
    const toggle = page.getByRole("button", { name: "Agent Dock", exact: true });
    await expect(toggle).toBeVisible();
    for (const floating of await page.getByRole("button", { name: "Open Bot Dock" }).all()) {
      expect(await textUnder(page, (await floating.boundingBox())!), "text under the Open Bot Dock button").toEqual([]);
    }
    await toggle.click();
    await expect(page.getByTestId("bot-dock")).toBeVisible();
  });
}

test("a wide window keeps the Open Bot Dock button at the bottom right of Chat", async ({ page, request }) => {
  const id = await newChat(request, "Wide");
  // a wide window opens the dock by itself; a closed one is the button
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/chat?session=${id}`);
  const button = (await page.getByRole("button", { name: "Open Bot Dock" }).boundingBox())!;
  // fixed at 1rem from the right and bottom edges
  expect(Math.round(button.x + button.width)).toBe(1280 - 16);
  expect(Math.round(button.y + button.height)).toBe(800 - 16);
});

test("a wide window keeps the Open Bot Dock button at the bottom right of the other pages too", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/settings");
  const button = (await page.getByRole("button", { name: "Open Bot Dock" }).boundingBox())!;
  expect(Math.round(button.x + button.width)).toBe(1280 - 16);
  expect(Math.round(button.y + button.height)).toBe(800 - 16);
});

// QA-05 N-03: Send is at least 32 px wide at phone width, and what it was (28 px) at the PC's.
test("Send is at least 32 px wide at 390 px and unchanged at 1280 px", async ({ page, request }) => {
  const id = await newChat(request, "Touch targets");
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/chat?session=${id}`);
  const send = chat(page).getByRole("button", { name: "Send", exact: true });
  await expect(send).toBeVisible();
  const phone = (await send.boundingBox())!;
  expect(phone.width).toBeGreaterThanOrEqual(32);
  expect(phone.height).toBeGreaterThanOrEqual(32);
  await page.setViewportSize({ width: 1280, height: 800 });
  const wide = (await send.boundingBox())!;
  expect(Math.round(wide.width)).toBe(28);
  expect(Math.round(wide.height)).toBe(28);
});

// QA-05 N-04: a turn that failed is stored as the server's marker ("The reply failed. Harness 'claude' exited with code 1.": its
// own sentence, never the harness's text). The fake harness of this run cannot fail, so the read of the chat after the reload is
// given that marker as the last message; everything else is the real server, and Send again runs a real turn.
test("a failed turn after a reload shows the failure row with the stored sentence, and Retry sends the message before it", async ({ page, request }) => {
  const id = await newChat(request, "Failed turn");
  const marker = "The reply failed. Harness 'claude' exited with code 1.";
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv.slice(0, 3).join(" ") !== "chat sessions show" || !argv.includes(id)) return route.continue();
    const real = await route.fetch();
    const body = await real.json();
    const at = "2026-12-12T08:00:00Z";
    const stored = (n: number, role: string, content: string) => ({ id: `m_stored_${n}`, session_id: id, role, content, created_at: at, harness: "claude", model: null, context: null });
    body.data.messages = [stored(1, "user", "boom [[fail]]"), stored(2, "assistant", marker)];
    return route.fulfill({ response: real, json: body });
  });
  await page.goto(`/chat?session=${id}`);
  const notice = chat(page).getByRole("group", { name: "The reply failed" });
  await expect(notice).toContainText("The reply failed");
  await expect(notice).toContainText("Harness 'claude' exited with code 1.");
  await expect(chat(page).getByText(marker)).toHaveCount(0);
  if (process.env.VT_SHOTS) await page.screenshot({ path: `${process.env.VT_SHOTS}/failed-turn-after-reload.png` });

  const argv = await sentArgv(page, () => notice.getByRole("button", { name: "Retry" }).click());
  expect(argv.slice(-3)).toEqual(["--", id, "boom [[fail]]"]);
  await expect
    .poll(async () => (await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", id])).messages.map((m) => `${m.role}: ${m.content}`), { timeout: 30_000 })
    .toEqual(["user: boom [[fail]]", "assistant: echo: boom [[fail]]"]);
});

/** The argv of the `chat send` the page streams while `act` runs: what the turn carries. */
async function sentArgv(page: Page, act: () => Promise<void>): Promise<string[]> {
  const [request] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith("/api/v1/cli/stream") && (r.postDataJSON() as { argv: string[] }).argv[1] === "send"),
    act(),
  ]);
  return (request.postDataJSON() as { argv: string[] }).argv;
}

/** The value after a flag of an argv, or null when the flag is not there; a flag twice is a failure. */
function flagValue(argv: string[], name: string): string | null {
  const at = argv.indexOf(name);
  if (at < 0) return null;
  expect(argv.indexOf(name, at + 1), `${name} twice in ${argv.join(" ")}`).toBe(-1);
  return argv[at + 1]!;
}

test("Chat: the reasoning picker lists the levels of the harness and every turn carries the one picked", async ({ page, request }) => {
  const levels = (await data<{ items: string[] }>(request, ["chat", "reasoning", "claude"])).items;
  expect(levels.length).toBeGreaterThan(1);
  const level = levels.at(-1)!;
  const id = await newChat(request, "Reasoning");
  await page.goto(`/chat?session=${id}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();

  // next to the model control, with the levels of `chat reasoning` and the harness's own first
  const picker = chat(page).getByRole("combobox", { name: "Reasoning" });
  await expect(picker).toHaveText(/^Reasoning$/);
  await picker.click();
  const list = page.getByRole("listbox", { name: "Reasoning" });
  await expect(list.getByRole("option")).toHaveCount(levels.length + 1);
  await expect(list.locator('[data-value=""]')).toContainText("Default");
  for (const l of levels) await expect(list.locator(`[data-value="${l}"]`)).toHaveText(`Reasoning ${l}`);
  await list.locator(`[data-value="${level}"]`).click();
  await expect(picker).toHaveText(`Reasoning ${level}`);

  // the turn carries exactly that level, and the chat stores it
  await box.fill("first with a level");
  const first = await sentArgv(page, () => chat(page).getByRole("button", { name: "Send" }).click());
  expect(flagValue(first, "--reasoning")).toBe(level);
  await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
  const shown = await data<{ session: { reasoning: string | null } }>(request, ["chat", "sessions", "show", id]);
  expect(shown.session.reasoning).toBe(level);

  // the level stays for the next turn of the same harness
  await expect(picker).toHaveText(`Reasoning ${level}`);
  await box.fill("second with the same level");
  const second = await sentArgv(page, () => chat(page).getByRole("button", { name: "Send" }).click());
  expect(flagValue(second, "--reasoning")).toBe(level);
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });

  // another model has its own levels: the pick is forgotten
  await chat(page).getByRole("combobox", { name: "Harness and model" }).click();
  await page.getByRole("listbox", { name: "Harness and model" }).locator('[data-value="claude:sonnet"]').click();
  await expect(picker).toHaveText(/^Reasoning$/);
});

test("Chat: a chat nobody picked a level for sends no reasoning flag", async ({ page, request }) => {
  const id = await newChat(request, "No level");
  await page.goto(`/chat?session=${id}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();
  await box.fill("no level");
  const argv = await sentArgv(page, () => chat(page).getByRole("button", { name: "Send" }).click());
  expect(flagValue(argv, "--reasoning")).toBeNull();
});

/** The harness the notice tests switch to: `make web-e2e` points every harness but claude at the fake program and turns it off;
 * `devin` has no reasoning levels, so it is also the harness without a reasoning picker. */
const OTHER = "devin";

async function withOtherHarness(request: APIRequestContext, run: () => Promise<void>) {
  await data(request, ["chat", "harnesses", "set", OTHER, "--enable"]);
  try {
    await run();
  } finally {
    await data(request, ["chat", "harnesses", "set", OTHER, "--disable"]);
  }
}

async function pickEngine(page: Page, value: string) {
  await chat(page).getByRole("combobox", { name: "Harness and model" }).click();
  await page.getByRole("listbox", { name: "Harness and model" }).locator(`[data-value="${value}"]`).click();
}

test("switching the harness of a chat with messages says the new one does not see them; a new chat says nothing", async ({ page, request }) => {
  const notice = chat(page).getByText(`${OTHER} does not see the earlier messages of this chat.`);
  await withOtherHarness(request, async () => {
    const id = await newChat(request, "Switch");
    await page.goto(`/chat?session=${id}`);
    const box = chat(page).getByLabel("Message", { exact: true });
    await expect(box).toBeEnabled();
    await box.fill("a first question");
    await chat(page).getByRole("button", { name: "Send" }).click();
    await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
    await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
    await expect(notice).toHaveCount(0);

    // the other harness: the line shows, and this harness has no reasoning levels to pick
    await pickEngine(page, `${OTHER}:default`);
    await expect(notice).toBeVisible();
    await expect(chat(page).getByRole("combobox", { name: "Reasoning" })).toHaveCount(0);
    // back to the harness of the last turn: no line
    await pickEngine(page, "claude:haiku");
    await expect(notice).toHaveCount(0);
    await pickEngine(page, `${OTHER}:default`);
    await expect(notice).toBeVisible();

    // a new chat has no messages to hide
    const fresh = await newChat(request, "Fresh");
    await page.goto(`/chat?session=${fresh}`);
    await expect(chat(page).getByLabel("Message", { exact: true })).toBeEnabled();
    await pickEngine(page, `${OTHER}:default`);
    await expect(chat(page).getByRole("combobox", { name: "Harness and model" })).toContainText(OTHER);
    await expect(notice).toHaveCount(0);
  });
});

// UX11-22: the fake harness answers with the prompt itself, so a prompt in Markdown comes back as an answer in Markdown.
test("an answer in Markdown: a table cut to 8 rows and sortable, code with Copy, a link to a page of the app, a picture not available", async ({ page, request, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const id = await newChat(request, "Markdown");
  await page.goto(`/chat?session=${id}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();
  const table = ["| Alpha | Return |", "|---|---:|", ...Array.from({ length: 10 }, (_, at) => `| a${at} | ${10 - at}.0 % |`)].join("\n");
  await box.fill(`Ranking\n\n${table}\n\n\`\`\`sql\nSELECT count(*) FROM bars\n\`\`\`\n\nSee [the runs](/research/runs).\n\n![drawdown](img:dd_demo)`);
  await chat(page).getByRole("button", { name: "Send" }).click();
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });

  const answer = chat(page).getByRole("table");
  await expect(answer.getByRole("row")).toHaveCount(1 + 8);
  await chat(page).getByRole("button", { name: "Show all 10 rows" }).click();
  await expect(answer.getByRole("row")).toHaveCount(1 + 10);
  const header = answer.getByRole("columnheader", { name: /Return/ });
  await header.getByRole("button").click();
  await expect(header).toHaveAttribute("aria-sort", "ascending");
  await expect(answer.getByRole("row").nth(1)).toContainText("a9");

  await expect(chat(page).getByRole("group", { name: "Code, sql" })).toContainText("SELECT count(*) FROM bars");
  await chat(page).getByRole("button", { name: "Copy code" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("SELECT count(*) FROM bars");
  await expect(chat(page).getByRole("note", { name: "Picture not available: drawdown" })).toBeVisible();

  await chat(page).getByRole("link", { name: "the runs" }).click();
  await expect(page).toHaveURL(/\/research\/runs$/);
});

// The fake harness makes no tool calls, so the read of the chat is given the rows a turn stored; the rest is the real server.
test("a stored turn draws its rows between the question and the answer: a thought, tool calls folded, a notice", async ({ page, request }) => {
  const id = await newChat(request, "Stored rows");
  const at = "2026-12-12T08:00:00Z";
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv.slice(0, 3).join(" ") !== "chat sessions show" || !argv.includes(id)) return route.continue();
    const real = await route.fetch();
    const body = await real.json();
    const stored = (n: number, role: string, content: string) => ({ id: `m_stored_${n}`, session_id: id, role, content, created_at: at, harness: "claude", model: null, context: null });
    body.data.messages = [stored(1, "user", "Rank the alphas"), stored(2, "assistant", "mom_demo is first.")];
    body.data.items = [
      { id: "1", kind: "reasoning", at, text: "Sharpe first", message_id: "m_stored_1" },
      { id: "2", kind: "tool", at, name: "Bash", input: "vth runs list", state: "done", output: "3 runs", message_id: "m_stored_1" },
      { id: "3", kind: "tool", at, name: "Read", input: "alphas/mom.py", state: "failed", output: "no such file", message_id: "m_stored_1" },
      { id: "4", kind: "notice", at, text: "Context was compacted", message_id: "m_stored_1" },
    ];
    return route.fulfill({ response: real, json: body });
  });
  await page.goto(`/chat?session=${id}`);
  const log = chat(page).getByRole("log", { name: "Messages with Analyst e2e" });
  await expect(log.getByText("mom_demo is first.")).toBeVisible();
  await log.getByRole("button", { name: /Thought/ }).click();
  await expect(log.getByText("Sharpe first")).toBeVisible();
  const fold = log.getByRole("button", { name: /2 tool calls/ });
  await expect(fold).toContainText("1 failed");
  await fold.click();
  await expect(log.getByText("vth runs list")).toBeVisible();
  await expect(log.getByText("Context was compacted")).toBeVisible();
  const text = (await log.textContent()) ?? "";
  expect(text.indexOf("Rank the alphas")).toBeLessThan(text.indexOf("2 tool calls"));
  expect(text.indexOf("Context was compacted")).toBeLessThan(text.indexOf("mom_demo is first."));
});

test("an agent's sessions are tabs with Home pinned; New session starts one with the harness picked; Renew Home asks and opens the new Home", async ({ page, request }) => {
  const bot = "chat-tabs-e2e";
  const purge = () => cli(request, ["bots", "delete", "--purge", "--", bot]);
  await purge();
  await data(request, ["bots", "create", bot, "--name", "Tabs E2E", "--harness", "claude"]);
  try {
    const home = (await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", bot])).session.id;
    const study = (await data<{ id: string }>(request, ["chat", "sessions", "new", "--bot", bot, "--title", "Drawdown study"])).id;
    await page.goto(`/chat?session=${study}`);
    const tabs = chat(page).getByRole("tablist", { name: "Chats with Tabs E2E" });
    await expect(tabs.getByRole("tab")).toHaveText(["Home", "Drawdown study"]);
    await expect(tabs.getByRole("tab", { name: "Drawdown study" })).toHaveAttribute("aria-selected", "true");
    await expect(chat(page).getByRole("heading", { level: 1, name: "Tabs E2E" })).toBeVisible();

    await chat(page).getByRole("button", { name: "New session" }).click();
    const menu = page.getByRole("menu");
    await expect(menu.getByRole("menuitem", { name: /Renew Home session/ })).toBeVisible();
    const before = page.url();
    await menu.getByRole("menuitem", { name: /claude/i }).click();
    await expect.poll(() => page.url()).not.toBe(before);
    const fresh = new URL(page.url()).searchParams.get("session")!;
    expect([home, study]).not.toContain(fresh);
    await expect(tabs.getByRole("tab")).toHaveCount(3);

    await tabs.getByRole("tab", { name: "Home" }).click();
    await expect(page).toHaveURL(new RegExp(`session=${home}$`));
    await chat(page).getByRole("button", { name: "Chat actions" }).click();
    await page.getByRole("menu").getByRole("menuitem", { name: /Renew Home/ }).click();
    const dialog = page.getByRole("dialog", { name: "Renew Tabs E2E's Home?" });
    await dialog.getByRole("button", { name: "Renew Home" }).click();
    await expect(dialog).toBeHidden();
    await expect(chat(page).getByText("Home was renewed. The Home it replaces is kept in All chats.")).toBeVisible();
    const renewed = (await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", bot])).session.id;
    expect(renewed).not.toBe(home);
    await expect(page).toHaveURL(new RegExp(`session=${renewed}$`));
  } finally {
    await purge();
  }
});
