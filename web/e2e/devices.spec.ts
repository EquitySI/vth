import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Devices and Settings on the PC against a real server (Spec 16 sections 13.3, 18.1 and 18.28, Spec 30 section 12.7): the
 * System menu opens both, Devices shows the remote-off state of a server started without --remote and only reads,
 * `remote rename` refuses a device it does not know, /pair lands on /devices, and Settings shows the version, switches
 * the theme and the language and sends no check of its own. The server's web requests go to the closed port of
 * scripts/web_e2e.py, so no check reaches a host. Screenshots go to `test-results/devices/`.
 */

const SHOTS = "test-results/devices";

const systemMenu = (page: Page) => page.getByRole("button", { name: /^(System|Hệ thống)/ });

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      sessionStorage.setItem("seeded", "1");
    }
  });
});

async function openFromMenu(page: Page, item: string) {
  await systemMenu(page).click();
  await page.getByRole("menuitem", { name: item, exact: true }).click();
}

/** Every command the page sends through the gateway, by call. */
function recordCommands(page: Page): string[][] {
  const sent: string[][] = [];
  page.on("request", (request) => {
    if (request.method() !== "POST" || !new URL(request.url()).pathname.startsWith("/api/v1/cli")) return;
    const body = request.postDataJSON() as { argv?: string[] } | null;
    if (body?.argv) sent.push(body.argv);
  });
  return sent;
}

const updateCalls = (sent: string[][]) => sent.filter((argv) => argv[0] === "update");

test("the System menu opens Devices and Settings", async ({ page }) => {
  await page.goto("/");
  await openFromMenu(page, "Devices");
  await expect(page).toHaveURL(/\/devices$/);
  await expect(page.getByRole("heading", { level: 1, name: "Devices" })).toBeVisible();
  await openFromMenu(page, "Settings");
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
});

test("Devices shows that remote mode is off, with no Pair button", async ({ page }) => {
  await page.goto("/devices");
  await expect(page.getByText("Remote mode is off", { exact: true })).toBeVisible();
  await expect(page.getByText("vth serve --remote --host auto", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Pair a phone" })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/devices-off.png` });
});

test("the Devices page only reads, and the rename it sends is a command the server knows", async ({ page, request }) => {
  const sent = recordCommands(page);
  await page.goto("/devices");
  await expect(page.getByText("Remote mode is off", { exact: true })).toBeVisible();
  expect(sent.filter((argv) => argv[0] === "remote" && !["status", "devices"].includes(argv[1] ?? ""))).toEqual([]);
  const renamed = await (await cli(request, ["remote", "rename", "d_nope", "--name", "kitchen tablet"])).json();
  expect(renamed.ok).toBe(false);
  expect(renamed.error.message).toBe("device 'd_nope' not found");
});

test("/pair lands on /devices", async ({ page }) => {
  await page.goto("/pair");
  await expect(page).toHaveURL(/\/devices$/);
  await expect(page.getByRole("heading", { level: 1, name: "Devices" })).toBeVisible();
});

test("Settings shows the version that vth version prints", async ({ page, request }) => {
  const body = await (await cli(request, ["version"])).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  const { version, engine, python } = body.data as { version: string; engine: string; python: string };
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expect(page.getByText(`vth ${version}`, { exact: true })).toBeVisible();
  await expect(page.getByText(engine, { exact: true }).first()).toBeVisible();
  await expect(page.getByText(python, { exact: true })).toBeVisible();
});

test("Settings switches to the dark theme and to Tiếng Việt, and both survive a reload", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/settings-light.png` });

  // Theme and Language are tabs of Settings (UX-08m).
  await page.getByRole("tab", { name: "Theme" }).click();
  await page.getByRole("radiogroup", { name: "Theme" }).getByRole("radio", { name: "Dark" }).check();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.screenshot({ path: `${SHOTS}/settings-dark.png` });

  await page.getByRole("tab", { name: "Language" }).click();
  await page.getByRole("combobox", { name: "Language" }).click();
  await page.getByRole("option", { name: "Tiếng Việt" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "vi");
  await expect(page.getByRole("heading", { level: 1, name: "Cài đặt" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/settings-vi.png` });

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("lang", "vi");
  await expect(page.getByRole("heading", { level: 1, name: "Cài đặt" })).toBeVisible();
  await page.getByRole("tab", { name: "Giao diện" }).click();
  await expect(page.getByRole("radiogroup", { name: "Giao diện" }).getByRole("radio", { name: "Tối" })).toBeChecked();
});

test("the browser sends one update check per page load, the shell's: never --force, never update install", async ({ page }) => {
  const sent = recordCommands(page);
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  // The server's web requests go to a closed port, so the shell's check fails and Settings says so, with the version kept.
  await expect(page.getByText("The update check failed")).toBeVisible();
  await expect(page.getByText("The version that runs is shown above.")).toBeVisible();
  expect(updateCalls(sent)).toEqual([["update", "check"]]);

  // Opening other pages and coming back sends no second check.
  await openFromMenu(page, "Devices");
  await expect(page).toHaveURL(/\/devices$/);
  await openFromMenu(page, "Settings");
  await expect(page.getByText("The update check failed")).toBeVisible();
  expect(updateCalls(sent)).toEqual([["update", "check"]]);

  // A reload is a new page load: one more, still without --force.
  await page.reload();
  await expect(page.getByText("The update check failed")).toBeVisible();
  expect(updateCalls(sent)).toEqual([["update", "check"], ["update", "check"]]);
  expect(sent.some((argv) => argv.includes("--force") || argv.includes("install"))).toBe(false);
  expect(sent.some((argv) => argv[0] === "remote" && ["pair", "revoke"].includes(argv[1] ?? ""))).toBe(false);
});
