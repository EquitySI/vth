import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { closeSync, existsSync, mkdtempSync, openSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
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
  await expect(chat(page).getByPlaceholder("Ask Analyst e2e, @ to mention agents or files")).toBeVisible();
  // the mark in the composer names the harness that answers
  await expect(chat(page).getByRole("button", { name: /^Harness: Claude/i })).toBeVisible();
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
  { locale: "en", send: "Send", message: "Message" },
  { locale: "vi", send: "Gửi", message: "Tin nhắn" },
] as const;

// Below 1 024 px the web is the app (SH-13): Chat with no dock and no floating button over the composer (SH-19).
for (const { locale, send, message } of LOCALES) {
  test(`phone width (${locale}): a real click on Send sends, and no dock button covers the composer`, async ({ page, request }) => {
    const id = await newChat(request, `Phone ${locale}`);
    await page.addInitScript((value) => localStorage.setItem("vt-locale", value), locale);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/chat?session=${id}`);
    const box = chat(page).getByRole("textbox", { name: message, exact: true });
    await expect(box).toBeEnabled();

    const text = `phone ping ${locale}`;
    await box.fill(text);
    await expect(page.getByRole("button", { name: /Bot Dock|Agent Dock/ })).toHaveCount(0);

    // A real click, not Enter and not forced: Playwright refuses it when another element receives the pointer.
    await chat(page).getByRole("button", { name: send }).click();
    await expect(chat(page).getByText(text).first()).toBeVisible();
    await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
    const shown = await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", id]);
    expect(shown.messages.map((m) => m.role)).toEqual(["user", "assistant"]);

    // A second message: still no dock on the app.
    await box.fill(`${text} again`);
    await chat(page).getByRole("button", { name: send }).click();
    await expect(chat(page).getByText(`${text} again`).first()).toBeVisible();
    await expect(chat(page).getByText("echo:", { exact: false })).toHaveCount(2, { timeout: 30_000 });
    await expect(page.getByTestId("bot-dock")).toHaveCount(0);
  });
}

// The pages with text at the bottom right under the old floating button: none is drawn (SH-19); the top bar has the
// Agent Dock button. At the narrowest PC window: below it the web is the app, where these pages land on Chat.
for (const [name, address] of [["New alpha", "/research/alphas/new"], ["Settings", "/settings"], ["Download data", "/research/datasets/download"]] as const) {
  test(`narrowest PC window: ${name} has no floating dock button over its text, and the top bar button opens the dock`, async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.goto(address);
    const toggle = page.getByRole("button", { name: "Agent Dock", exact: true });
    await expect(toggle).toBeVisible();
    await expect(page.getByRole("button", { name: /^Open (Bot|Agent) Dock/ })).toHaveCount(0);
    await toggle.click();
    await expect(page.getByTestId("bot-dock")).toBeVisible();
  });
}

// The dock never sits beside Chat (SH-09, SH-19): a wide Chat has no floating button and no top bar toggle.
test("a wide window has no dock button on Chat", async ({ page, request }) => {
  const id = await newChat(request, "Wide");
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/chat?session=${id}`);
  await expect(chat(page).getByRole("textbox", { name: "Message", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: /^Open (Bot|Agent) Dock/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Agent Dock/ })).toHaveCount(0);
});

test("a wide window opens the dock from the top bar on the other pages, with no floating button", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 380, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/settings");
  await expect(page.getByRole("button", { name: /^Open (Bot|Agent) Dock/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Agent Dock", exact: true }).click();
  await expect(page.getByTestId("bot-dock")).toBeVisible();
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
  // The page draws the wide layout after the window has its new size.
  const wide = async () => {
    const box = await send.boundingBox();
    return box && [Math.round(box.width), Math.round(box.height)];
  };
  await expect.poll(wide).toEqual([28, 28]);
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

/** "high" as the Effort row writes it: "High". */
const capital = (word: string) => `${word.charAt(0).toUpperCase()}${word.slice(1)}`;

/** The name `chat models` gives a model of claude: the row of the model popover. */
async function modelName(request: APIRequestContext, id: string): Promise<string> {
  const models = (await data<{ items: { id: string; name: string }[] }>(request, ["chat", "models", "claude"])).items;
  return models.find((model) => model.id === id)?.name ?? id;
}

test("Chat: the model popover's Effort lists the levels of the harness and every turn carries the one picked", async ({ page, request }) => {
  const levels = (await data<{ items: string[] }>(request, ["chat", "reasoning", "claude"])).items;
  expect(levels.length).toBeGreaterThan(1);
  const level = levels.at(-1)!;
  const id = await newChat(request, "Reasoning");
  await page.goto(`/chat?session=${id}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();

  // the chip beside Send opens the popover: the models, then Effort with the harness's own first
  const chip = chat(page).getByTitle("Model and reasoning level");
  await chip.click();
  const popup = page.getByRole("dialog", { name: "Model and reasoning level" });
  await expect(popup.getByRole("radio")).toHaveCount(levels.length + 1);
  await expect(popup.getByRole("radio").first()).toHaveText("Default");
  for (const l of levels) await expect(popup.getByRole("radio", { name: capital(l), exact: true })).toBeVisible();
  await popup.getByRole("radio", { name: capital(level), exact: true }).click();
  await expect(chip).toContainText(capital(level));

  // the turn carries exactly that level, and the chat stores it
  await box.fill("first with a level");
  const first = await sentArgv(page, () => chat(page).getByRole("button", { name: "Send" }).click());
  expect(flagValue(first, "--reasoning")).toBe(level);
  await expect(chat(page).getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
  const shown = await data<{ session: { reasoning: string | null } }>(request, ["chat", "sessions", "show", id]);
  expect(shown.session.reasoning).toBe(level);

  // the level stays for the next turn of the same harness
  await expect(chip).toContainText(capital(level));
  await box.fill("second with the same level");
  const second = await sentArgv(page, () => chat(page).getByRole("button", { name: "Send" }).click());
  expect(flagValue(second, "--reasoning")).toBe(level);
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });

  // another model has its own levels: the pick is forgotten
  await pickEngine(page, "claude", await modelName(request, "sonnet"));
  await expect(chip).not.toContainText(capital(level));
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

/** Picks the harness, then (by its name) a model in the model popover; Escape puts away the Effort row it leaves open. */
async function pickEngine(page: Page, harness: string, model?: string) {
  await chat(page).getByRole("button", { name: /^Harness: / }).click();
  await page.getByRole("menu", { name: "Switch harness for this chat" }).getByRole("menuitemradio", { name: new RegExp(harness, "i") }).click();
  if (model) {
    await chat(page).getByTitle("Model and reasoning level").click();
    await page.getByRole("dialog", { name: "Model and reasoning level" }).getByRole("option").filter({ hasText: model }).click();
    await page.keyboard.press("Escape");
  }
}

test("switching the harness of a chat with messages says the new one does not see them; a new chat says nothing", async ({ page, request }) => {
  const notice = chat(page).getByText(new RegExp(`Harness switched to ${OTHER}\\. It does not see the earlier messages of this chat\\.`, "i"));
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
    await pickEngine(page, OTHER);
    await expect(notice).toBeVisible();
    await chat(page).getByTitle("Model and reasoning level").click();
    await expect(page.getByRole("dialog", { name: "Model and reasoning level" }).getByRole("radio")).toHaveCount(0);
    await page.keyboard.press("Escape");
    // back to the harness of the last turn: its row says only that it switched
    await pickEngine(page, "claude", await modelName(request, "haiku"));
    await expect(chat(page).getByText(/^Harness switched to Claude[^.]*$/i)).toBeVisible();
    await expect(notice).toHaveCount(1);

    // a new chat has no messages to hide
    const fresh = await newChat(request, "Fresh");
    await page.goto(`/chat?session=${fresh}`);
    await expect(chat(page).getByLabel("Message", { exact: true })).toBeEnabled();
    await pickEngine(page, OTHER);
    await expect(chat(page).getByRole("button", { name: new RegExp(`^Harness: ${OTHER}`, "i") })).toBeVisible();
    await expect(notice).toHaveCount(0);
  });
});

// UX11-22: the fake harness answers with the prompt itself, so a prompt in Markdown comes back as an answer in Markdown.
test("an answer in Markdown: a table cut to 8 rows and sortable, code with Copy, a link to a page of the app, a picture the session does not have", async ({ page, request, context }) => {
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
  await expect(chat(page).getByRole("group", { name: "Image could not load: drawdown" })).toBeVisible();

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
    await expect(chat(page).getByText("Home renewed", { exact: true }).first()).toBeVisible();
    const renewed = (await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", bot])).session.id;
    expect(renewed).not.toBe(home);
    await expect(page).toHaveURL(new RegExp(`session=${renewed}$`));
  } finally {
    await purge();
  }
});

// UX11-39: the composer. A file goes only to `chat files add`; the message names it with `--file`, and the fake
// harness echoes its prompt, which lists the file.
test("Attach: a file uploads into the chat, the message names it, and the harness gets it", async ({ page, request }) => {
  const id = await newChat(request, "Files");
  const adds: string[][] = [];
  page.on("request", (r) => {
    if (!r.url().endsWith("/api/v1/cli")) return;
    const argv = (r.postDataJSON() as { argv?: string[] }).argv ?? [];
    if (argv.slice(0, 3).join(" ") === "chat files add") adds.push(argv);
  });
  await page.goto(`/chat?session=${id}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();
  await chat(page).getByRole("button", { name: "Attach" }).click();
  await expect(page.getByText("Upload a file")).toBeVisible();
  await page.keyboard.press("Escape");

  // a type the PC does not take is refused here, and nothing is sent for it
  await chat(page).locator('input[type="file"]').setInputFiles({ name: "logo.svg", mimeType: "image/svg+xml", buffer: Buffer.from("<svg/>") });
  const refused = chat(page).getByRole("group", { name: "File 1: logo.svg" });
  await expect(refused).toContainText("Type not supported");
  await refused.getByRole("button", { name: "Remove logo.svg" }).click();
  expect(adds).toHaveLength(0);

  await box.fill("What is in");
  await chat(page).locator('input[type="file"]').setInputFiles({ name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("# Notes\nfees\n") });
  const tile = chat(page).getByRole("group", { name: "File 1: notes.md" });
  await expect(tile).toContainText("13 B", { timeout: 30_000 });
  expect(adds).toEqual([["chat", "files", "add", "--name", "notes.md", "--base64", "--", id, "-"]]);
  await expect(box).toHaveValue("What is in File #1 ");

  const argv = await sentArgv(page, () => chat(page).getByRole("button", { name: "Send" }).click());
  expect(flagValue(argv, "--file")).toBe("notes.md");
  await expect(chat(page).getByText("echo: What is in File #1")).toBeVisible({ timeout: 30_000 });
  await expect(chat(page).getByRole("button", { name: "Send" })).toBeVisible({ timeout: 30_000 });
  // the question is stored as typed; the harness got the file's line after it, so the echo names the file
  const shown = await data<{ messages: { role: string; content: string }[] }>(request, ["chat", "sessions", "show", id]);
  expect(shown.messages.map((m) => m.role)).toEqual(["user", "assistant"]);
  expect(shown.messages[0]!.content).toBe("What is in File #1");
  expect(shown.messages[1]!.content).toContain("notes.md");

  // the files come from the PC, so they are there after a reload
  await page.reload();
  await expect(chat(page).getByRole("list", { name: "Files" }).getByRole("listitem")).toHaveText(["notes.md13 B"]);
});

/** For a prompt with "[[steps]]" the fake harness makes two tool calls, each ended by a file of the test, and a picture. */
const STEPS = `
if "[[steps]]" in prompt:
    import base64, os, pathlib, time

    def call(number, command, output):
        key = f"t{number}"
        event({"tool": {"key": key, "name": "Bash", "state": "running", "input": command}})
        gate, until = pathlib.Path(__file__).with_name(f"step-{number}"), time.monotonic() + 40
        while not gate.exists() and time.monotonic() < until:
            time.sleep(0.05)
        event({"tool": {"key": key, "state": "done", "output": output}})

    call(1, "vth runs list", "3 runs")
    call(2, "vth alphas library", "1 alpha")
    red = "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGP4z8AARwzEcQCukw/x0F8jngAAAABJRU5ErkJggg=="
    pathlib.Path(os.environ["VT_CHAT_PICTURES_DIR"], "equity.png").write_bytes(base64.b64decode(red))
    text = "Equity so far:\\n\\n![Equity](img:equity)"
    event({"result": text, "session_id": "sess-web-e2e"})
    raise SystemExit(0)
`;

test("a second window sees the rows of a running turn as they come, each once; the time of a call stays, and the picture opens", async ({ page, browser, request }) => {
  const home = (await data<{ home: string }>(request, ["config", "show"])).home;
  const program = join(home, "fake_claude.py");
  const before = readFileSync(program, "utf-8");
  const gate = (number: number) => join(home, `step-${number}`);
  const put = (text: string) => {
    writeFileSync(`${program}.new`, text, { mode: 0o755 });
    renameSync(`${program}.new`, program);
  };
  const start = 'event({"session_id"';
  expect(before).toContain(start);
  put(before.replace(start, `${STEPS}\n${start}`));
  const other = await browser.newPage();
  try {
    const id = await newChat(request, "Two windows");
    await page.goto(`/chat?session=${id}`);
    await chat(page).getByLabel("Message", { exact: true }).fill("Plot the equity [[steps]]");
    await chat(page).getByRole("button", { name: "Send" }).click();
    await expect(chat(page).getByText("Bash vth runs list")).toBeVisible({ timeout: 30_000 });

    const log = chat(other).getByRole("log", { name: "Messages with Analyst e2e" });
    await other.goto(`/chat?session=${id}`);
    await expect(log.getByText("Bash vth runs list")).toHaveCount(1);
    await expect(chat(other).getByText(/is replying to a message from another device/)).toBeVisible();
    if (process.env.VT_SHOTS) await other.screenshot({ path: `${process.env.VT_SHOTS}/live-rows-1.png` });
    writeFileSync(gate(1), "");
    await expect(log.getByText("Bash vth alphas library")).toHaveCount(1, { timeout: 10_000 });
    await expect(log.getByText("Bash vth runs list")).toHaveCount(1);
    if (process.env.VT_SHOTS) await other.screenshot({ path: `${process.env.VT_SHOTS}/live-rows-2.png` });
    writeFileSync(gate(2), "");
    await expect(log.getByText("Equity so far:")).toHaveCount(1, { timeout: 10_000 });
    await expect(chat(other).getByText(/is replying to a message/)).toHaveCount(0);

    // After a reload the calls are there once, each with the time the PC kept.
    await other.reload();
    await log.getByRole("button", { name: /2 tool calls/ }).click();
    for (const command of ["Bash vth runs list", "Bash vth alphas library"]) {
      const row = log.getByRole("button").filter({ hasText: command });
      await expect(row).toHaveCount(1);
      await expect(row).toContainText(/\d(\.\d)?\s(ms|s)/);
    }
    await log.getByRole("button", { name: "Open picture: Equity" }).click();
    await expect(other.getByRole("dialog", { name: "Picture" }).getByRole("img", { name: "Equity" })).toBeVisible();
  } finally {
    await other.close();
    put(before);
    for (const number of [1, 2]) rmSync(gate(number), { force: true });
  }
});

test("the composer: @ mentions an agent, the model popover searches, Page context switches, a / command answers with a chip", async ({ page, request }) => {
  const id = await newChat(request, "Composer");
  const page_ = "/research/datasets/e2e-none";
  await page.goto(`/chat?session=${id}&context=${encodeURIComponent(page_)}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();

  await box.fill(`Please ask @${BOT.slice(0, 4)}`);
  await page.getByRole("listbox", { name: "Mention" }).getByRole("option", { name: new RegExp(`@${BOT}`) }).click();
  await expect(box).toHaveValue(`Please ask @${BOT} `);

  await chat(page).getByTitle("Model and reasoning level").click();
  const popup = page.getByRole("dialog", { name: "Model and reasoning level" });
  await popup.getByRole("combobox", { name: "Search models" }).fill("zebra");
  await expect(popup.getByText("No match")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(popup).toHaveCount(0);

  // The page of the address is offered, and goes along only after the switch is turned on.
  const context = chat(page).getByRole("switch", { name: "Page context" });
  await expect(context).toHaveAttribute("title", `Page context: ${page_}`);
  await expect(context).toHaveAttribute("aria-checked", "false");
  await context.click();
  await expect(context).toHaveAttribute("aria-checked", "true");
  await expect(chat(page).getByText("The open page is sent in the background, not shown here.")).toBeVisible();
  await context.click();
  await expect(context).toHaveAttribute("aria-checked", "false");

  await box.fill("/clear");
  await box.press("Enter");
  const said = chat(page).getByText("View cleared. The history is kept: the rows are only hidden here.");
  await expect(said).toBeVisible();
  await expect(said.locator("..").getByText("/clear", { exact: true })).toBeVisible();
});

// ---- servers of their own: `script` (Python) sets up `work` and starts `vth serve` there ----

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..", "..");
const PYTHON = [join(ROOT, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";

/** Starts it with `work/site` on its import path; its log stands for a terminal, so its page can be paired. */
async function serve(script: string, work: string): Promise<{ at: string; server: ChildProcess }> {
  const port = await new Promise<number>((done, fail) => {
    const probe = createServer();
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      probe.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
  const log = openSync(join(work, "server.log"), "a");
  const server = spawn(PYTHON, ["-c", script, HERE, work, String(port)], { cwd: ROOT, env: { ...process.env, PYTHONPATH: `${join(work, "site")}:${ROOT}` }, stdio: ["ignore", log, log] });
  closeSync(log);
  const at = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 600 && server.exitCode === null; attempt += 1) {
    if (await fetch(`${at}/healthz`).then((answer) => answer.ok, () => false)) return { at, server };
    await new Promise((wait) => setTimeout(wait, 100));
  }
  await stopServer(server);
  throw new Error(`the server did not answer /healthz: ${readFileSync(join(work, "server.log"), "utf8").slice(-2000)}`);
}

async function stopServer(server: ChildProcess | undefined): Promise<void> {
  if (server && server.exitCode === null) {
    const gone = new Promise((done) => server.once("exit", done));
    server.kill("SIGTERM");
    await Promise.race([gone, new Promise((wait) => setTimeout(wait, 5_000))]);
    if (server.exitCode === null) server.kill("SIGKILL");
  }
}

// ---- a harness that a plugin brings (FINAL-7608) ----

// The demo harness of the plugin checker: its package is on the server's import path (`site`) as pip would leave it, the
// program it starts is a script that repeats its last word, and the catalog that lists it is a git repository on disk
// (plugin_catalog.py). The server stands in the foreground of a terminal that is a file, so its page can be paired.
const HARNESS_SERVER = `
import importlib, json, os, sys
from pathlib import Path
here, work, port = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, str(here))
import plugin_catalog as shelf
from vector_trading.extensions.check import FIXTURES
from vector_trading.services import plugin_starter
entry = FIXTURES / "_base" / "harness"
code = "src/vth/community_kimnt93/demo/__init__.py"
if not (work / "site").exists():
    module = work / "site" / code.removeprefix("src/")
    info = work / "site" / "kimnt93_demo-1.0.0.dist-info"
    module.parent.mkdir(parents=True)
    info.mkdir()
    module.write_text((entry / code).read_text())
    (info / "METADATA").write_text("Metadata-Version: 2.1\\nName: kimnt93.demo\\nVersion: 1.0.0\\n")
    (info / "entry_points.txt").write_text("[vector_trading.harnesses]\\nkimnt93-demo = vth.community_kimnt93.demo:DemoHarness\\n")
    program = work / "bin" / "demo-agent"
    program.parent.mkdir()
    program.write_text(f"#!{sys.executable}\\nimport json, sys\\nprint(json.dumps({{'session': 's-1'}}))\\nprint(json.dumps({{'text': 'echo: ' + sys.argv[-1]}}))\\n")
    program.chmod(0o755)
    importlib.invalidate_caches()  # the folder was not there when Python started
shelf._home(work)
os.environ["PATH"] = f"{work / 'bin'}:/usr/bin:/bin"
repo = work / "community"
if not repo.exists():
    repo.mkdir()
    shelf._git(repo, "init", "-q")
    build = '[build-system]\\nrequires = ["setuptools>=77"]\\nbuild-backend = "setuptools.build_meta"\\n\\n'
    folder = "harness/kimnt93/demo/1.0.0"
    shelf._write(repo, {f"{folder}/pyproject.toml": build + (entry / "pyproject.toml").read_text(), f"{folder}/{code}": (entry / code).read_text()})
    version = {"version": "1.0.0", "folder": folder, "commit": shelf._commit(repo, "the harness")}
    line = {"owner": "kimnt93", "name": "demo", "title": "Demo harness", "kind": "harness", "package": "kimnt93.demo", "latest": "1.0.0", "versions": [version]}
    index = {"schema": "vth.plugin.catalog.v4", "revision": 1, "generated_at": shelf.STAMP, "entries": [line]}
    shelf._write(repo, {"index.json": json.dumps(index)})
    shelf._commit(repo, "the catalog")
    for name in ("allowFilter", "allowAnySHA1InWant"):
        shelf._git(repo, "config", f"uploadpack.{name}", "true")
shelf._use(work, repo)
shelf._pairable(work)
known = plugin_starter.rows()
mine = plugin_starter.Row("kimnt93/demo", "harness", ("kimnt93-demo",), "chat", "Demo Agent in the chat: starts the program demo-agent.", ("demo-agent",))
plugin_starter.rows = lambda: (mine, *known)
from vector_trading.cli import main as cli
sys.argv = ["vth", "serve", "--host", "127.0.0.1", "--port", port, "--home", str(work / "home")]
cli.main()
`;

test.describe("a harness plugin", () => {
  let work = "";
  let server: ChildProcess | undefined;

  async function start(): Promise<string> {
    const started = await serve(HARNESS_SERVER, work);
    server = started.server;
    return started.at;
  }

  const stop = () => stopServer(server);

  test.beforeAll(() => {
    work = mkdtempSync(join(tmpdir(), "vth-chat-harness-"));
  });
  test.afterAll(async () => {
    await stop();
    if (work) rmSync(work, { recursive: true, force: true });
  });

  test("answers a chat under its own name; with the plugin gone the chat keeps that name and Install opens its review", async ({ browser }) => {
    test.setTimeout(180_000);
    const shoot = async (page: Page, name: string) => {
      if (process.env.VT_SHOTS) await page.screenshot({ path: `${process.env.VT_SHOTS}/${name}.png` });
    };
    const open = async (address: string) => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      page.setDefaultTimeout(15_000);
      const outside: string[] = [];
      const thrown: string[] = [];
      page.on("request", (request) => (/^(data|blob):/.test(request.url()) || request.url().startsWith(new URL(address).origin) ? undefined : outside.push(request.url())));
      page.on("pageerror", (error) => thrown.push(error.message));
      await page.goto(address);
      return { page, clean: () => expect([...outside, ...thrown]).toEqual([]) };
    };

    const first = await start();
    const { page, clean } = await open(`${first}/chat`);
    await chat(page).getByRole("button", { name: "New chat" }).first().click();
    const dialog = page.getByRole("dialog", { name: "New chat" });
    await dialog.getByRole("combobox", { name: "Agent" }).click();
    await page.getByRole("option", { name: "No agent (plain chat)" }).click();
    await dialog.getByRole("combobox", { name: "Harness" }).click();
    await page.getByRole("option", { name: "Demo Agent" }).click();
    await dialog.getByRole("button", { name: "Start chat" }).click();
    await expect(chat(page).getByRole("button", { name: "Harness: Demo Agent. Switch harness for this chat" })).toBeVisible({ timeout: 30_000 });
    await chat(page).getByLabel("Message", { exact: true }).fill("ping the demo");
    await chat(page).getByRole("button", { name: "Send" }).click();
    await expect(chat(page).getByText("echo: ping the demo").first()).toBeVisible({ timeout: 30_000 });
    await expect(chat(page).getByText(/ · Demo Agent/).first()).toBeVisible();
    await shoot(page, "chat-demo-harness");
    clean();
    const address = new URL(page.url());
    await page.close();
    await stop();

    // The package is gone, as after `pip uninstall`.
    rmSync(join(work, "site", "kimnt93_demo-1.0.0.dist-info"), { recursive: true });
    rmSync(join(work, "site", "vth"), { recursive: true });
    const again = await start();
    const next = await open(`${again}${address.pathname}${address.search}`);
    await expect(chat(next.page).getByText("This chat needs the plugin Demo harness")).toBeVisible({ timeout: 30_000 });
    await expect(chat(next.page).getByText("echo: ping the demo").first()).toBeVisible();
    await expect(chat(next.page).getByText(/ · kimnt93-demo/).first()).toBeVisible();
    await expect(chat(next.page).getByRole("button", { name: "Send" })).toBeDisabled();
    await shoot(next.page, "chat-missing-plugin");
    await chat(next.page).getByRole("button", { name: "Install Demo harness" }).click();
    const review = next.page.getByRole("dialog");
    await expect(review.getByRole("heading", { name: "Install kimnt93/demo 1.0.0" })).toBeVisible();
    // Nothing is prepared before the page is paired with the code on the terminal, and nothing is installed after it.
    await expect(review.getByText("A code appears in the terminal where vth serve runs. Type it here.")).toBeVisible({ timeout: 30_000 });
    const code = () => [...(existsSync(join(work, "terminal.txt")) ? readFileSync(join(work, "terminal.txt"), "utf8") : "").matchAll(/type this code there: ([0-9A-Z]{4}-[0-9A-Z]{4})/g)].at(-1)?.[1] ?? "";
    await expect.poll(code, { timeout: 10_000 }).not.toBe("");
    await review.getByRole("textbox", { name: "Code from the terminal" }).fill(code());
    await review.getByRole("button", { name: "Pair this page" }).click();
    await expect(review.getByText("This runs code on this computer with your rights")).toBeVisible({ timeout: 60_000 });
    await expect(review.getByRole("button", { name: /^Install kimnt93\/demo 1\.0\.0/ })).toBeDisabled();
    await shoot(next.page, "chat-install-review");
    next.clean();
    await next.page.close();
  });
});

// ---- a hand-over between agents (FINAL-79) ----

// The chief of staff, and a department whose head is `lead` and whose member is `scout`. The made-up harness of the CLI
// test runs the real `vth chat send` for a prompt `HAND <json list of {bot, message}>`.
const HANDOVER_SERVER = `
import importlib, os, sys
from datetime import UTC, datetime
from pathlib import Path
work, port = Path(sys.argv[2]), sys.argv[3]
for name in [name for name in os.environ if name.startswith("VT_")]:
    del os.environ[name]
(work / "userhome").mkdir()
os.environ["HOME"] = str(work / "userhome")
os.environ["PATH"] = "/usr/bin:/bin"
from tests.cli.test_chat_handover import PROGRAM
from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import install
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.store import BotStore
install(work / "site", "claude")
importlib.invalidate_caches()
home = work / "home"
program = work / "made-claude"
program.write_text(PROGRAM.format(python=sys.executable))
program.chmod(0o755)
def clock():
    return datetime.now(UTC)
departments = Departments(bots_root(home), clock)
store = BotStore(home, clock, departments=departments)
store.ensure_father()
departments.create("research")
for bot in ("lead", "scout"):
    store.create(bot, name=bot.title(), department="research")
departments.edit("research", head="lead")
seed_harness(home, "claude", program, model="haiku", enabled=True)
from vector_trading.cli import main as cli
sys.argv = ["vth", "serve", "--host", "127.0.0.1", "--port", port, "--home", str(home)]
cli.main()
`;

test.describe("a hand-over between agents", () => {
  let work = "";
  let server: ChildProcess | undefined;

  test.beforeAll(() => {
    work = mkdtempSync(join(tmpdir(), "vth-chat-handover-"));
  });
  test.afterAll(async () => {
    await stopServer(server);
    if (work) rmSync(work, { recursive: true, force: true });
  });

  test("goes from the card of the sender to the receiving chat and back, for the chief of staff and for a head", async ({ browser }) => {
    test.setTimeout(240_000);
    const started = await serve(HANDOVER_SERVER, work);
    server = started.server;
    const page = await browser.newPage({ baseURL: started.at, viewport: { width: 1440, height: 900 } });
    page.setDefaultTimeout(15_000);
    const outside: string[] = [];
    const thrown: string[] = [];
    page.on("request", (request) => (/^(data|blob):/.test(request.url()) || request.url().startsWith(started.at) ? undefined : outside.push(request.url())));
    page.on("pageerror", (error) => thrown.push(error.message));

    for (const [bot, name] of [["father", "Chief of staff"], ["lead", "Lead"]] as const) {
      const home = await data<{ session: { id: string } }>(page.request, ["chat", "sessions", "home", "--bot", bot]);
      const message = `Check mom_demo for ${name}`;
      await page.goto(`/chat?session=${home.session.id}`);
      await chat(page).getByLabel("Message", { exact: true }).fill(`HAND ${JSON.stringify([{ bot: "scout", message }])}`);
      await chat(page).getByRole("button", { name: "Send" }).click();
      const sent = chat(page).getByRole("article", { name: `${name} to Scout, replied` });
      await expect(sent).toContainText(message, { timeout: 90_000 });
      await sent.getByRole("link", { name: "Open Scout's chat" }).click();

      // The link is looked for inside each card, so its locator starts at the page.
      const back = page.getByRole("link", { name: `Open ${name}'s chat` });
      const received = chat(page).getByRole("article").filter({ has: back });
      await expect(received).toHaveAttribute("data-direction", "incoming");
      await expect(received).toContainText(message);
      await expect(page).not.toHaveURL(new RegExp(home.session.id));
      await expect(chat(page).getByRole("article", { name: /^You, / })).toHaveCount(0);
      await back.click();
      await expect(page).toHaveURL(new RegExp(`/chat\\?session=${home.session.id}$`));
      await expect(sent).toBeVisible();
    }
    expect([...outside, ...thrown]).toEqual([]);
    await page.close();
  });
});
