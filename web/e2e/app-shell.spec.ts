import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * The web below 1 024 px on a real `vth serve` (FINAL-6901): Chat, Agents and Settings in the person's own order, in the
 * bottom bar of a phone with More and in the side rail of a tablet with Arrange; the pages of Settings; and what a person
 * could reach before and still can, by its row K1 to K6. Rows K7 to K11 need a server that stops, no network or the
 * desktop app: they are in tests/app-shell.test.tsx.
 */

// `make web-e2e` seeds this agent with the fake claude harness.
const AGENT = process.env.VT_E2E_BOT ?? "analyst-e2e";
const SETTINGS_PAGES = [
  ["/settings/appearance", "Appearance", "Giao diện"],
  ["/settings/tabs", "Tabs", "Các tab"],
  ["/settings/troubleshooting", "Troubleshooting", "Khắc phục sự cố"],
  ["/settings/about", "About", "Giới thiệu"],
] as const;

async function data<T>(request: APIRequestContext, argv: string[]): Promise<T> {
  const body = await (await cli(request, argv)).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

const newChat = async (request: APIRequestContext, title: string) => (await data<{ id: string }>(request, ["chat", "sessions", "new", "--bot", AGENT, "--title", title])).id;

const nav = (page: Page) => page.getByRole("navigation", { name: /^(Main navigation|Điều hướng chính)$/ });
const place = (page: Page, name: string) => nav(page).getByRole("button", { name, exact: true });
const places = (page: Page) => nav(page).getByRole("button").allTextContents();
const heading = (page: Page, name: string | RegExp) => page.getByRole("heading", { level: 1, name });
const press = (page: Page, name: string | RegExp) => page.getByRole("button", { name }).click();
const message = (page: Page) => page.locator("main").getByLabel("Message", { exact: true });
const theme = (page: Page) => page.evaluate(() => document.documentElement.getAttribute("data-theme"));

/** What scrolls sideways: the document, or a box of the page that is cut by its own edge. */
const sideways = (page: Page) =>
  page.evaluate(() => {
    const root = document.documentElement;
    const main = document.querySelector("main");
    return [
      ...(root.scrollWidth > root.clientWidth ? [`the document is ${root.scrollWidth} px in ${root.clientWidth} px`] : []),
      ...(main && main.scrollWidth > main.clientWidth + 1 ? [`the page is ${main.scrollWidth} px in ${main.clientWidth} px`] : []),
    ];
  });

/** The buttons a person sees that have no name. */
async function nameless(page: Page): Promise<string[]> {
  const found: string[] = [];
  for (const button of await page.getByRole("button", { name: /^$/ }).all()) {
    found.push(await button.evaluate((element) => element.outerHTML.slice(0, 160)));
  }
  return found;
}

for (const [device, width, height] of [["phone", 390, 844], ["tablet", 820, 1180]] as const) {
  const phone = device === "phone";
  const last = phone ? "More" : "Arrange";

  test.describe(`${device} (${width} px)`, () => {
    test.use({ viewport: { width, height } });

    test("has the three places, starts on Chat and sends an address it does not have to Chat, replaced in the history", async ({ page }) => {
      await page.goto("/");
      await expect(page).toHaveURL(/\/chat(\?|$)/);
      await expect(place(page, "Chat")).toHaveAttribute("aria-current", "page");
      expect(await places(page)).toEqual(["Chat", "Agents", "Settings", last]);
      await page.goto("/agents");
      await expect(heading(page, "Agents")).toBeVisible();
      await page.goto("/research/alphas");
      await expect(page).toHaveURL(/\/chat(\?|$)/);
      await page.goBack();
      await expect(page).toHaveURL(/\/agents$/);
      // The first-run page stands alone only from the desktop width up (FINAL-77): below it, it is not one of the app's.
      await page.goto("/welcome");
      await expect(page).toHaveURL(/\/chat(\?|$)/);
      await expect(place(page, "Chat")).toHaveAttribute("aria-current", "page");
    });

    test("K1: Chat is one press from every place, and its addresses still open", async ({ page, request }) => {
      const id = await newChat(request, `Reach ${width}`);
      for (const from of ["/agents", `/agents/${AGENT}`, "/settings", "/settings/about"]) {
        await page.goto(from);
        await place(page, "Chat").click();
        await expect(page).toHaveURL(/\/chat(\?|$)/);
        await expect(place(page, "Chat")).toHaveAttribute("aria-current", "page");
      }
      await page.goto(`/chat?session=${id}&context=${encodeURIComponent("/research/datasets/none")}`);
      await expect(page.getByRole("button", { name: `Switch session: Reach ${width}` })).toBeVisible();
      // The page to talk about stays in the address, as before: the app's composer has no switch for it.
      await expect(page).toHaveURL(/context=%2Fresearch%2Fdatasets%2Fnone/);
      await page.goto(`/chat?bot=${AGENT}&draft=${encodeURIComponent("Read this first")}`);
      await expect(page).toHaveURL(/session=/);
      await expect(message(page)).toHaveValue("Read this first");
    });

    test("K2: a chat keeps its sessions with a search, its new session, its actions and its composer", async ({ page, request }) => {
      const id = await newChat(request, `Tools ${width}`);
      await page.goto(`/chat?session=${id}`);
      await expect(message(page)).toBeEnabled();
      // The search of the server finds a chat by its messages, so this one gets one.
      await message(page).fill(`word${width} for the search`);
      await page.locator("main").getByRole("button", { name: "Send" }).click();
      await expect(page.locator("main").getByText("echo:", { exact: false }).first()).toBeVisible({ timeout: 30_000 });

      await page.getByRole("button", { name: `Switch session: Tools ${width}` }).click();
      const sheet = page.getByRole("dialog", { name: "Chats" });
      await sheet.getByRole("searchbox", { name: "Search chats" }).fill(`word${width}`);
      await expect(sheet.getByRole("button", { name: new RegExp(`Tools ${width}`) }).first()).toBeVisible();
      await sheet.getByRole("button", { name: "New session" }).click();
      const start = page.getByRole("dialog", { name: "New session" });
      await expect(start.getByRole("list", { name: "Harnesses" })).toBeVisible();
      await expect(start.getByRole("button", { name: /Renew Home session/ })).toBeVisible();
      await page.keyboard.press("Escape");

      await page.goto(`/chat?session=${id}`);
      await press(page, "Chat actions");
      for (const item of ["Rename chat", "Copy address", "Delete chat", "New chat with another agent..."]) {
        await expect(page.getByRole("menuitem", { name: item })).toBeVisible();
      }
    });

    test("K3: the list of agents keeps its departments, its search, Hire a template and New agent", async ({ page }) => {
      await page.goto("/chat");
      await place(page, "Agents").click();
      await expect(heading(page, "Agents")).toBeVisible();
      await expect(page.getByRole("heading", { level: 2 }).first()).toBeVisible();
      await expect(page.getByRole("button", { name: /^Hire a template/ })).toBeVisible();
      await expect(page.getByRole("button", { name: "New agent" })).toBeVisible();
      await page.getByRole("searchbox", { name: "Find an agent" }).fill("no agent has this name");
      await expect(page.getByText("No agent matches")).toBeVisible();
    });

    test("K4: an agent's page keeps its session menu and its three tabs, beside the list from 700 px", async ({ page }) => {
      await page.goto(`/agents/${AGENT}`);
      await expect(page.getByRole("tab", { name: "Home" })).toBeVisible();
      await expect(page.getByRole("searchbox", { name: "Find an agent" })).toHaveCount(phone ? 0 : 1);
      await page.getByRole("tab", { name: /^Sessions/ }).click();
      await expect(page).toHaveURL(/\?tab=sessions$/);
      await page.getByRole("tab", { name: "Skills" }).click();
      await expect(page).toHaveURL(/\?tab=skills$/);
      await page.reload();
      await expect(page.getByRole("tab", { name: "Skills" })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByRole("button", { name: /^New session/ })).toBeVisible();
    });

    test("K5: the theme", async ({ page }) => {
      for (const [from, name, value] of [["/chat", "Dark", "dark"], ["/agents", "Light", "light"], [`/agents/${AGENT}`, "Auto", null]] as const) {
        await page.goto(from);
        // Only what is on the screen is pressed, from the place a person is in.
        await place(page, "Settings").click();
        await press(page, /^Appearance/);
        await page.getByRole("radio", { name }).check();
        await expect.poll(() => theme(page)).toBe(value);
        await page.reload();
        await expect(page.getByRole("radio", { name })).toBeChecked();
        expect(await theme(page)).toBe(value);
      }
    });

    test("K6: the language", async ({ page }) => {
      for (const [from, settings, appearance, name, title] of [
        ["/chat", "Settings", /^Appearance/, "Tiếng Việt", "Giao diện"],
        ["/agents", "Cài đặt", /^Giao diện/, "English", "Appearance"],
        [`/agents/${AGENT}`, "Settings", /^Appearance/, "Tiếng Việt", "Giao diện"],
      ] as const) {
        await page.goto(from);
        await place(page, settings).click();
        await press(page, appearance);
        await press(page, name);
        await expect(heading(page, title)).toBeVisible();
        await page.reload();
        await expect(heading(page, title)).toBeVisible();
      }
    });

    test(`the order: Settings is put first in ${last}, is there after a reload, and the start is still Chat`, async ({ page }) => {
      await page.goto("/chat");
      await press(page, last);
      const sheet = page.getByRole("dialog", { name: last });
      expect(await sideways(page)).toEqual([]);
      expect(await nameless(page)).toEqual([]);
      // Nothing is under the line with three places, so it is not named.
      await expect(sheet.getByText(phone ? "Under More" : "Under the line")).toHaveCount(0);
      await sheet.getByRole("button", { name: "Move Settings up" }).click();
      await sheet.getByRole("button", { name: "Move Settings up" }).click();
      expect(await places(page)).toEqual(["Settings", "Chat", "Agents", last]);
      await sheet.getByRole("button", { name: "Done" }).click();
      await expect(sheet).toHaveCount(0);
      await page.reload();
      await expect.poll(() => places(page)).toEqual(["Settings", "Chat", "Agents", last]);
      await page.goto("/");
      await expect(page).toHaveURL(/\/chat(\?|$)/);

      // The handle moves a place too, and a name opens its place.
      await press(page, last);
      const row = (name: string) => sheet.getByRole("listitem").filter({ hasText: name });
      const from = (await row("Settings").locator("[data-handle]").boundingBox())!;
      const to = (await row("Agents").boundingBox())!;
      await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
      await page.mouse.down();
      await page.mouse.move(from.x + from.width / 2, to.y + to.height / 2, { steps: 6 });
      await page.mouse.up();
      await expect.poll(() => places(page)).toEqual(["Chat", "Agents", "Settings", last]);
      await expect(sheet.getByRole("button", { name: "Reset the order" })).toBeDisabled();
      await sheet.getByRole("button", { name: "Agents", exact: true }).click();
      await expect(page).toHaveURL(/\/agents$/);
      await expect(sheet).toHaveCount(0);
    });

    test("Back from Settings returns to the same chat with its draft", async ({ page, request }) => {
      const id = await newChat(request, `Draft ${width}`);
      await page.goto(`/chat?session=${id}`);
      await expect(message(page)).toBeEnabled();
      await message(page).fill("half a question");
      await place(page, "Settings").click();
      await press(page, /^Tabs/);
      await expect(heading(page, "Tabs")).toBeVisible();
      await press(page, "Back to Settings");
      await expect(heading(page, "Settings")).toBeVisible();
      await page.goBack();
      await expect(page).toHaveURL(new RegExp(`session=${id}`));
      await expect(message(page)).toHaveValue("half a question");
    });

    test("Troubleshooting checks the connection and copies text with no path; About has the version", async ({ page, request }) => {
      const { version } = await data<{ version: string }>(request, ["version"]);
      await page.goto("/settings/troubleshooting");
      await press(page, "Check the connection");
      await expect(page.getByRole("list", { name: "Connection" })).toContainText("Connected");
      await page.evaluate(() => {
        const kept: string[] = [];
        Object.assign(window, { copied: kept });
        Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (text: string) => void kept.push(text) } });
      });
      await press(page, "Copy diagnostics");
      await expect(page.getByText("Copied")).toBeVisible();
      const copied = (await page.evaluate(() => (window as unknown as { copied: string[] }).copied)).join("\n");
      expect(copied.split("\n").map((line) => line.split(":")[0])).toEqual(["server name", "server address", "connection", "server version", "engine", "python"]);
      expect(copied).toContain(`server version: ${version}`);
      expect(copied).not.toMatch(/\/(home|tmp|root|Users|opt)\//);
      await press(page, "Back to Settings");
      await press(page, /^About/);
      await expect(page.locator("main").getByText(version).first()).toBeVisible();
    });

    for (const [locale, mode] of [["en", "light"], ["en", "dark"], ["vi", "light"], ["vi", "dark"]] as const) {
      test(`each place and each page of Settings (${locale}, ${mode}): nothing scrolls sideways and each button has a name`, async ({ page }) => {
        await page.addInitScript(([lang, look]) => {
          localStorage.setItem("vt-locale", lang);
          localStorage.setItem("vt-theme", look);
        }, [locale, mode] as const);
        const pages: (readonly [string, string | RegExp])[] = [
          ["/chat", /./],
          ["/agents", locale === "vi" ? /./ : "Agents"],
          [`/agents/${AGENT}`, /./],
          ["/settings", locale === "vi" ? "Cài đặt" : "Settings"],
          ...SETTINGS_PAGES.map(([address, en, vi]) => [address, locale === "vi" ? vi : en] as const),
        ];
        for (const [address, title] of pages) {
          await page.goto(address);
          await expect(heading(page, title).first(), address).toBeVisible();
          expect(await theme(page), address).toBe(mode);
          expect(await sideways(page), address).toEqual([]);
          expect(await nameless(page), address).toEqual([]);
          expect(await page.locator("[data-platform='app']").first().getAttribute("data-width"), address).toBe(device);
        }
      });
    }
  });
}

test.describe("PC (1024 px)", () => {
  test.use({ viewport: { width: 1024, height: 800 } });

  test("the addresses of the app's Settings become those of the PC", async ({ page }) => {
    for (const [address] of SETTINGS_PAGES) {
      await page.goto(address);
      await expect(page).toHaveURL(address === "/settings/appearance" ? /\/settings\?tab=theme$/ : /\/settings$/);
      await expect(page.getByRole("tab", { name: "General" })).toBeVisible();
    }
  });
});
