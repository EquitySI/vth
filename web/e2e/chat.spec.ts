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
  await expect(chat(page).getByRole("button", { name: "Chat Overnight check" })).toBeVisible();
  await expect(chat(page).getByText("No messages yet. Ask Analyst e2e anything.")).toBeVisible();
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

    // And the dock is still reachable: the button opens it.
    await open.click();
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
