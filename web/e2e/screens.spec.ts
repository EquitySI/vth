import { readFileSync } from "node:fs";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Every page of the list (`screens.json`, Spec 26 section 9.4) on a real `vth serve`, at the narrowest PC window and at a
 * usual one: its parts are visible, nothing scrolls sideways, and it throws no error that nobody caught. One run goes
 * through the whole list and says every part that is gone. `web/tests/screens.test.ts` keeps the list whole.
 */

interface Entry {
  screen: string;
  /** `{run}` and `{optimize}` stand for the ids of a backtest and of an optimization. */
  at: string;
  /** "error": every command of the page is answered with status 500. */
  fake?: "error";
  /** Pairs of an ARIA role and a name, as a person or a screen reader finds them. */
  parts: [role: Parameters<Page["getByRole"]>[0], name: string][];
}

const { screens } = JSON.parse(readFileSync(new URL("./screens.json", import.meta.url), "utf8")) as { screens: Entry[] };

const SIZES = [
  { width: 1024, height: 800 },
  { width: 1440, height: 900 },
];
/** How long a part may take to show. */
const PATIENCE = 5_000;
/** A broken build has a problem on every page: the test stops here and does not use up the time of the job. */
const MOST = 10;

const COMMANDS = "**/api/v1/cli";
// The sample home has no account: this one is of the bundled `fake` connector (no network, no money, made-up fields). A home
// takes its name once: added again after its removal, it has no session and shows no position.
const ACCOUNT = "fake:screens";

const ids: Record<string, string> = {};
const withIds = (text: string) => text.replace(/\{(\w+)\}/g, (_, name: string) => ids[name] ?? name);

async function answer(request: APIRequestContext, argv: string[], stdin: string | null = null) {
  const envelope = await (await request.post("/api/v1/cli", { data: { argv, stdin } })).json();
  expect(envelope.ok, JSON.stringify(envelope.error)).toBe(true);
  return envelope.data;
}

test.use({ colorScheme: "light", locale: "en-US" });

test.beforeAll(async ({ request }) => {
  const runs = await answer(request, ["runs", "list", "--alpha", "sample_momentum", "--kind", "backtest", "--state", "succeeded", "--page-size", "1"]);
  ids.run = runs.items[0].id;
  ids.optimize = (await answer(request, ["optimize", "-a", "sample_momentum", "-d", "sample_panel", "--grid", "lookback=[10,15]"])).run_id;
  await answer(request, ["connectors", "add", "fake", "--account", "screens", "--env", "sandbox", "--fields-file", "-"], JSON.stringify({ api_key: "made-up", api_secret: "made-up" }));
  await answer(request, ["connectors", "auth", ACCOUNT]);
});

test.afterAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", ACCOUNT, "--yes"]);
});

/** What scrolls sideways: the document, and the box the page scrolls in (the first scrolling box around `main`). */
const sideways = (page: Page) =>
  page.evaluate(() => {
    let box = document.querySelector("main")?.parentElement ?? null;
    while (box !== null && !/(auto|scroll)/.test(getComputedStyle(box).overflowY)) box = box.parentElement;
    return [document.documentElement, box].flatMap((element) =>
      element !== null && element.scrollWidth > element.clientWidth + 1 ? [`${element.scrollWidth} px in ${element.clientWidth} px`] : [],
    );
  });

/** Opens one entry and says what is wrong with it, one line for each problem, with what to do. */
async function problemsOf(page: Page, entry: Entry, thrown: string[]): Promise<string[]> {
  const where = `${entry.screen.charAt(0).toUpperCase()}${entry.screen.slice(1)} at ${page.viewportSize()?.width} px (${entry.at})`;
  thrown.length = 0;
  if (entry.fake) await page.route(COMMANDS, (route) => route.fulfill({ status: 500, json: {} }));
  await page.goto(withIds(entry.at));
  // The shell and the page each have a `main`: the parts are the page's own, in the inner one.
  const own = page.locator("main main");
  const seen = await Promise.all(
    entry.parts.map(([role, name]) =>
      own.getByRole(role, { name: withIds(name), exact: true }).filter({ visible: true }).first().waitFor({ timeout: PATIENCE }).then(() => true, () => false),
    ),
  );
  let wide: string[] = [];
  await expect.poll(async () => (wide = await sideways(page)).length, { timeout: PATIENCE }).toBe(0).catch(() => undefined);
  if (entry.fake) await page.unroute(COMMANDS);
  return [
    ...entry.parts.filter((_, i) => !seen[i]).map(([role, name]) => `${where} lacks ${role} "${name}". Bring it back in the page of that route, or change its line in web/e2e/screens.json and say why in the pull request.`),
    ...wide.map((size) => `${where} scrolls sideways: ${size}. Make it fit in the page of that route.`),
    ...thrown.map((message) => `${where} throws "${message}", and nothing catches it. Fix it in the page of that route.`),
  ];
}

test("every page of the list has its parts, fits its window and throws nothing", async ({ page }) => {
  test.setTimeout(300_000);
  // The Agent Dock is closed: the page has the whole window beside the left bar.
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false })));
  const thrown: string[] = [];
  page.on("pageerror", (error) => thrown.push(error.message));

  const problems: string[] = [];
  for (const size of SIZES) {
    await page.setViewportSize(size);
    for (const entry of screens) {
      if (problems.length < MOST) problems.push(...(await problemsOf(page, entry, thrown)));
    }
  }
  if (problems.length >= MOST) problems.push(`The test stopped after ${problems.length} problems, before the end of the list. Fix these and run it again.`);
  if (problems.length > 0) throw new Error(problems.join("\n"));
});
