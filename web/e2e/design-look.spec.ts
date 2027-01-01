import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * The look of the design on a real `vth serve` (FINAL-77): the font that the browser really used, read over the DevTools
 * protocol and not from the style; the licence of the font in the built app; no request to another host; and `/welcome`
 * alone, with each of its ways out and the browser's Back.
 */

test.use({ viewport: { width: 1440, height: 900 } });

interface DrawnFont {
  familyName: string;
  isCustomFont: boolean;
  glyphCount: number;
}

const PAGES = [
  ["Home", "/"],
  ["Agents", "/agents"],
  ["Plugins", "/plugins"],
  ["Settings", "/settings"],
] as const;

/** A line of Vietnamese with every letter that it writes, in both cases. */
const VIETNAMESE = "Tiếng Việt: aăâbcdđeêghiklmnoôơpqrstuưvxy AĂÂĐÊÔƠƯ àảãáạ ằẳẵắặ ầẩẫấậ èẻẽéẹ ềểễếệ ìỉĩíị òỏõóọ ồổỗốộ ờởỡớợ ùủũúụ ừửữứự ỳỷỹýỵ";

/** The fonts Chromium drew the text of one element with; `settled` waits for the fonts that are still loading first. */
async function drawnFonts(page: Page, element: Locator, { settled = true } = {}): Promise<DrawnFont[]> {
  if (settled) await page.evaluate(() => document.fonts.ready);
  await element.evaluate((node) => node.setAttribute("data-font-probe", ""));
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send("DOM.enable");
    await cdp.send("CSS.enable");
    const { root } = await cdp.send("DOM.getDocument", { depth: 0 });
    const { nodeId } = await cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector: "[data-font-probe]" });
    return (await cdp.send("CSS.getPlatformFontsForNode", { nodeId })).fonts;
  } finally {
    await element.evaluate((node) => node.removeAttribute("data-font-probe"));
    await cdp.detach();
  }
}

/**
 * Marks the first element of `scope` that holds text of its own and is drawn, and gives it. A plain one is no heading, no
 * control, no code and no number, and holds more than a word.
 */
async function textIn(page: Page, scope: string, { plain }: { plain: boolean }): Promise<Locator> {
  const mark = plain ? "data-drawn-plain" : "data-drawn-own";
  await expect
    .poll(
      () =>
        page.evaluate(
          ([scope, plain, mark]) => {
            const skip = "h1, h2, h3, h4, button, a, code, pre, .num, .mono, [data-variant='mono'], [data-variant='number']";
            const holds = (element: Element) =>
              [...element.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? "").trim().length > (plain ? 8 : 0)) &&
              (element as HTMLElement).offsetParent !== null &&
              (!plain || element.closest(skip) === null);
            document.querySelector(`[${mark}]`)?.removeAttribute(mark);
            const found = [...document.querySelectorAll(`${scope}, :is(${scope}) *`)].find(holds);
            found?.setAttribute(mark, "");
            return found !== undefined;
          },
          [scope, plain, mark] as const,
        ),
      { message: `text in ${scope}` },
    )
    .toBe(true);
  return page.locator(`[${mark}]`);
}

const isInter = (font: DrawnFont) => font.isCustomFont && font.familyName.startsWith("Inter");

/** Every glyph of the element is drawn with the Inter that the app brings. */
async function expectInter(page: Page, element: Locator, what: string) {
  await expect
    .poll(
      async () => {
        const fonts = await drawnFonts(page, element);
        return fonts.length > 0 && fonts.every(isInter) ? "Inter" : JSON.stringify(fonts);
      },
      { message: what },
    )
    .toBe("Inter");
}

/** What the page may reach: its own origin, and bytes it holds itself. */
const local = (url: string, origin: string) => url.startsWith(`${origin}/`) || url.startsWith("data:") || url.startsWith("blob:");

const shell = (page: Page) => expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();

/** The welcome with nothing of the shell around it. */
async function bare(page: Page) {
  await expect(page.getByRole("heading", { level: 1, name: "Welcome to Vector Trading" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^System/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Agent Dock/ })).toHaveCount(0);
}

test("the font that draws the body text of /agents is Inter", async ({ page }) => {
  await page.goto("/agents");
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  await expectInter(page, await textIn(page, "main", { plain: true }), "the body text of /agents");
});

for (const [name, address] of PAGES) {
  test(`${name}: Inter draws the title, the body text and a button`, async ({ page }) => {
    await page.goto(address);
    await shell(page);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expectInter(page, await textIn(page, "main h1", { plain: false }), `the h1 of ${address}`);
    await expectInter(page, await textIn(page, "main", { plain: true }), `the body text of ${address}`);
    await expectInter(page, await textIn(page, "main button", { plain: false }), `a button of ${address}`);
  });
}

test("Inter draws Vietnamese: the words of the app and every letter of the alphabet", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("vt-locale", "vi"));
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 1, name: "Cài đặt" })).toBeVisible();
  await expectInter(page, await textIn(page, "main h1", { plain: false }), "the Vietnamese h1");
  await expectInter(page, await textIn(page, "main", { plain: true }), "the Vietnamese body text");
  await page.evaluate((text) => {
    const line = document.createElement("p");
    line.id = "vietnamese";
    line.textContent = text;
    document.querySelector("main")?.append(line);
  }, VIETNAMESE);
  await expectInter(page, page.locator("#vietnamese"), "every Vietnamese letter");
});

test("no request leaves the origin, and the font comes from the app", async ({ page, baseURL }) => {
  const origin = new URL(baseURL ?? "").origin;
  const asked: string[] = [];
  page.on("request", (request) => asked.push(request.url()));
  for (const address of [...PAGES.map(([, address]) => address), "/welcome"]) {
    await page.goto(address);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
  }
  expect(asked.filter((url) => !local(url, origin))).toEqual([]);
  expect(asked.filter((url) => url.startsWith(`${origin}/assets/`) && url.endsWith(".woff2"))).not.toEqual([]);
});

test("the built app carries the licence of the font, and its head names it", async ({ page }) => {
  await page.goto("/agents");
  const link = page.locator('head link[rel="license"]');
  await expect(link).toHaveAttribute("href", /^data:text\/plain;charset=utf-8,/);
  const href = (await link.getAttribute("href")) ?? "";
  expect(decodeURIComponent(href.slice(href.indexOf(",") + 1))).toContain("SIL OPEN FONT LICENSE Version 1.1");
});

test("a font that is a little late holds the first draw until it is there, so the text does not jump", async ({ page }) => {
  await page.route("**/*.woff2", async (route) => {
    await new Promise((done) => setTimeout(done, 300));
    await route.continue();
  });
  await page.addInitScript(() => {
    new MutationObserver((_, observer) => {
      if (document.querySelector("h1")) {
        const loaded = [...document.fonts].some((face) => face.family.includes("Inter") && face.status === "loaded");
        (window as unknown as { interAtFirstTitle: boolean }).interAtFirstTitle = loaded;
        observer.disconnect();
      }
    }).observe(document, { childList: true, subtree: true });
  });
  await page.goto("/agents");
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { interAtFirstTitle: boolean }).interAtFirstTitle)).toBe(true);
});

test("a font that does not come shows the next family of the token, and the page is not held back", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((done) => (release = done));
  await page.route("**/*.woff2", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/agents", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  const title = await textIn(page, "main h1", { plain: false });
  const before = await drawnFonts(page, title, { settled: false });
  expect(before, "a family draws the title").not.toEqual([]);
  expect(before.filter(isInter), JSON.stringify(before)).toEqual([]);
  release();
  await expectInter(page, title, "the title once the font has come");
});

test.describe("/welcome", () => {
  for (const width of [1024, 1440]) {
    test(`stands alone at ${width} px: no left bar, no top bar and no dock`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.goto("/welcome");
      await bare(page);
      await expect(page.getByText("Vector Trading", { exact: true })).toBeVisible();
      for (const name of ["Set up full example", "Start empty", "Take the tutorial"]) {
        await expect(page.getByRole("button", { name })).toBeVisible();
      }
    });
  }

  for (const [button, address] of [
    ["Start empty", /\/$/],
    ["Take the tutorial", /\/tutorial$/],
  ] as const) {
    test(`goes on with ${button}, and the browser's Back returns to it`, async ({ page }) => {
      await page.goto("/welcome");
      await page.getByRole("button", { name: button }).click();
      await expect(page).toHaveURL(address);
      await shell(page);
      await page.goBack();
      await expect(page).toHaveURL(/\/welcome$/);
      await bare(page);
    });
  }

  // A fund that is there (all of it, or in part) has other ways out. The server's answer to `examples status` is made up
  // here, so that no setup runs; every other command goes to the server.
  for (const [phase, button, address] of [
    ["set_up", "Open Home", /\/$/],
    ["set_up", "Meet the team", /\/agents$/],
    ["set_up", "See what was made", /\/settings\?tab=examples$/],
    ["partial", "Start with what exists", /\/$/],
  ] as const) {
    test(`of a fund that is ${phase} goes on with ${button}, and the browser's Back returns to it`, async ({ page }) => {
      const steps = Array.from({ length: 15 }, (_, at) => ({ index: at + 1, label: `step ${at + 1}`, state: phase === "partial" && at === 8 ? "failed" : "done", reason: null, error: null }));
      const fund = { phase, job: { id: "ex_1", kind: "setup", started_at: "2026-12-30T10:00:00Z" }, steps, items: [], total: steps.length, busy: false, finished_at: null };
      await page.route("**/api/v1/cli", async (route) => {
        const argv = (route.request().postDataJSON() as { argv?: string[] }).argv ?? [];
        if (argv.join(" ") !== "examples status") return route.continue();
        return route.fulfill({ json: { ok: true, schema: "vt.examples.status.v1", data: { generated: false, at: null, done: 0, failed: 0, running: false, guide: null, fund } } });
      });
      await page.goto("/welcome");
      await bare(page);
      await page.getByRole("button", { name: button, exact: true }).click();
      await expect(page).toHaveURL(address);
      await shell(page);
      await page.goBack();
      await expect(page).toHaveURL(/\/welcome$/);
      await bare(page);
    });
  }
});
