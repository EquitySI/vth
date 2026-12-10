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
