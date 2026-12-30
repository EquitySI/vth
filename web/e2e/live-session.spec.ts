import { type APIRequestContext, type Browser, type Page, expect, test } from "@playwright/test";
import { type ChildProcess, spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { cli } from "./cli";

// The live session of a demo account, on its page and in the chat (Spec 16 sections 18.19 and 18.24), against a real
// server. A second process writes the session's own files as a runner does, and `live status` of the server reads them: no
// session runs, no venue is asked, every value is made up. The plugin of a demo connector is not installed here, so the
// page gets the bundled `fake` account under the key of a demo account. Below 1024 px the web has no account page, so the
// card is drawn in a wide and in the narrowest PC window, and the line of the chat in a wide window and on a phone's width.
// Screenshots go to `test-results/live-session/`.

const SHOTS = "test-results/live-session";
const BOT = process.env.VT_E2E_BOT ?? "analyst-e2e";
const REAL = "fake:live-session";
const KEY = "binance-demo:main";
const WIDE = { name: "desktop", viewport: { width: 1400, height: 900 } };
const NARROW = { name: "narrow", viewport: { width: 1024, height: 800 } };
const PHONE = { name: "phone", viewport: { width: 390, height: 844 } };
/** A change shows with the next timed read, 15 s at most. */
const SHOWN = { timeout: 25_000 };

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const python = [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";

/** The runner's place: it holds the lock of the session and writes its state. One JSON line in, "ok" out. */
const RUNNER = `
import json, sys
from pathlib import Path
from vector_trading.connectors.service import AccountRef
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_session_base import EMPTY, Files
files = Files(Path(sys.argv[1]), AccountRef.parse(sys.argv[2]))
files.state.parent.mkdir(parents=True, exist_ok=True)
lock, held = FileLock(files.lock), False
for line in sys.stdin:
    state = json.loads(line)
    if state is None:
        files.state.unlink(missing_ok=True)
    else:
        files.write({**EMPTY, "v": 1, **state})
    alive = state is not None and state["state"] == "running"
    if alive and not held:
        held = lock.try_acquire()
    elif held and not alive:
        lock.release()
        held = False
    print("ok", flush=True)
`;

let runner: ChildProcess;
let answers: AsyncIterator<string>;

async function put(state: Record<string, unknown> | null) {
  runner.stdin?.write(`${JSON.stringify(state)}\n`);
  expect((await answers.next()).value).toBe("ok");
}

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString().replace(/\.\d+Z$/, "Z");
const running = (over: Record<string, unknown> = {}) => ({
  session: "l_0a1b2c3d", state: "running", started_at: minutesAgo(130), started_by: `bot:${BOT}`, alpha: "steady", dataset: "btc_1h", profile: "binance_spot", evidence: "120 decided bars",
  max_order_value: 1000, max_orders_per_bar: 50, bar: { at: minutesAgo(20), state: "done", reason: null }, counts: { decided: 2, skipped: 1, failed: 0, orders: 2, errors: 0 },
  checked_at: minutesAgo(0), back: { count: 1, last_at: minutesAgo(70) }, ...over,
});
const waiting = (reason = "VENUE", message = "The venue did not answer in time.") => running({ wait: { reason, since: minutesAgo(2), next_try: minutesAgo(-3), message } });
const stopped = () =>
  running({
    state: "stopped", stopped_at: minutesAgo(1), stop: { code: "LIVE_SESSION_FAILING", message: "Three bars in a row failed.", cause: "CONNECTOR_TIMEOUT" },
    bar: { at: minutesAgo(20), state: "failed", reason: "CONNECTOR_TIMEOUT", message: "The venue did not answer the order in time." }, counts: { decided: 5, skipped: 1, failed: 3, orders: 2, errors: 3 },
  });

/** The page gets the `fake` account under the key of a demo account; `live status` goes to the server as it is. */
async function asDemo(page: Page) {
  await page.route("**/api/v1/cli{,/stream}", async (route) => {
    const body = route.request().postData() ?? "";
    const { argv = [] } = JSON.parse(body || "{}") as { argv?: string[] };
    if (argv[0] === "live" && argv[1] === "status") return route.continue();
    const postData = body.replaceAll(KEY, REAL);
    if (route.request().url().endsWith("/stream")) return route.continue({ postData });
    const answer = await route.fetch({ postData });
    return route.fulfill({ response: answer, body: (await answer.text()).replaceAll(REAL, KEY) });
  });
}

/** Closes a page; a read that is on its way then is nobody's any more. */
async function close(page: Page) {
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.close();
}

/** What a person sees of the page now, without the sidebar. */
async function shot(page: Page, name: string) {
  const box = await page.getByRole("main").last().boundingBox();
  const size = page.viewportSize();
  const [x, y] = [Math.max(box?.x ?? 0, 0), Math.max(box?.y ?? 0, 0)];
  await page.screenshot({ path: `${SHOTS}/${name}.png`, clip: { x, y, width: (size?.width ?? 0) - x, height: (size?.height ?? 0) - y } });
}

async function answer(request: APIRequestContext, argv: string[], stdin: string | null = null) {
  const envelope = await (await request.post("/api/v1/cli", { data: { argv, stdin } })).json();
  expect(envelope.ok, JSON.stringify(envelope.error)).toBe(true);
  return envelope.data;
}

test.beforeAll(async ({ request }) => {
  const { home } = await answer(request, ["config", "show"]);
  const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: root, VT_HOME: home };
  runner = spawn(python, ["-c", RUNNER, home, KEY], { cwd: root, env, stdio: ["pipe", "pipe", "inherit"] });
  answers = createInterface({ input: runner.stdout! })[Symbol.asyncIterator]();
  await cli(request, ["connectors", "remove", REAL, "--yes"]);
  await answer(request, ["connectors", "add", "fake", "--account", "live-session", "--env", "sandbox", "--fields-file", "-"], JSON.stringify({ api_key: "made-up", api_secret: "made-up" }));
  await answer(request, ["connectors", "auth", REAL]);
});

test.afterAll(async ({ request }) => {
  await put(null);
  runner.stdin?.end();
  await cli(request, ["connectors", "remove", REAL, "--yes"]);
});

const openPages = (browser: Browser, sizes: (typeof WIDE)[], address: string) =>
  Promise.all(
    sizes.map(async ({ name, viewport }) => {
      const page = await browser.newPage({ viewport });
      await asDemo(page);
      await page.goto(address);
      return { name, page };
    }),
  );

test("the card says that a session runs, waits and stopped, in a wide and in the narrowest window, with nothing pressed", async ({ browser }) => {
  test.setTimeout(150_000);
  await put(running());
  const pages = await openPages(browser, [WIDE, NARROW], `/live/accounts?account=${KEY}`);
  const steps = [
    { state: "running", next: null, says: [/^Running since [\d: -]+\.$/, /^Last bar [\d: -]+, done\.$/, /^Came back 1 time, last /] },
    { state: "waiting", next: waiting(), says: ["The venue does not answer", "The venue did not answer in time.", /^Next try [\d: -]+$/] },
    { state: "stopped", next: stopped(), says: ["Three bars in a row failed.", "LIVE_SESSION_FAILING, CONNECTOR_TIMEOUT", "The venue did not answer the order in time."] },
  ];
  for (const { state, next, says } of steps) {
    if (next) await put(next);
    for (const { name, page } of pages) {
      const heading = page.getByRole("heading", { name: "Live session" });
      await expect(heading).toBeVisible(SHOWN);
      for (const text of says) await expect(page.getByText(text)).toBeVisible(SHOWN);
      await heading.scrollIntoViewIfNeeded();
      const card = page.locator("[data-tone]", { has: heading }).last();
      // It only shows: no button starts, stops, sends or cancels.
      await expect(card.getByRole("button")).toHaveCount(0);
      expect(await card.evaluate((box) => box.scrollWidth - box.clientWidth)).toBeLessThanOrEqual(0);
      await card.screenshot({ path: `${SHOTS}/card-${state}-${name}.png` });
      await shot(page, `page-${state}-${name}`);
    }
  }
  await Promise.all(pages.map(({ page }) => close(page)));
});

test("the chat of the agent that started it has one line that opens the account, is closed, and comes back with the next change", async ({ browser, request }) => {
  test.setTimeout(150_000);
  const chat = await answer(request, ["chat", "sessions", "new", "--bot", BOT, "--title", "Live session"]);
  await put(waiting());
  const pages = await openPages(browser, [WIDE, PHONE], `/chat?session=${chat.id}`);
  for (const { name, page } of pages) {
    const main = page.locator("main");
    await expect(main.getByText(`${KEY} waits:`)).toBeVisible(SHOWN);
    await expect(main.getByText("the venue does not answer.", { exact: true })).toBeVisible();
    await shot(page, `chat-waits-${name}`);
    await expect(main.getByRole("button", { name: `Open the account ${KEY}` })).toHaveCount(name === "phone" ? 0 : 1);
    // By the keyboard, as a press does it.
    await main.getByRole("button", { name: `Close ${KEY}` }).focus();
    await page.keyboard.press("Enter");
    await expect(main.getByText(`${KEY} waits:`)).toHaveCount(0);
    await page.reload();
    await expect(main.getByRole("textbox", { name: "Message", exact: true })).toBeVisible();
  }
  await put(stopped());
  for (const { name, page } of pages) {
    const main = page.locator("main");
    await expect(main.getByText(`${KEY} stopped:`)).toBeVisible(SHOWN);
    await expect(main.getByText(`${KEY} waits:`)).toHaveCount(0);
    await shot(page, `chat-stopped-${name}`);
    if (name === "desktop") {
      await main.getByRole("button", { name: `Open the account ${KEY}` }).click();
      await expect(page).toHaveURL(/\/live\/accounts\?account=binance-demo(:|%3A)main$/);
      await expect(page.getByRole("heading", { name: "Live session" })).toBeVisible();
    }
    await close(page);
  }
});
