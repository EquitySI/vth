import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EXTERNAL_HOSTS, externalUrl, openExternal, saveFile } from "../src/api/desktop";

const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

const desktop = (on: boolean) => {
  const scope = window as unknown as Record<string, unknown>;
  if (on) scope.__TAURI_INTERNALS__ = {};
  else delete scope.__TAURI_INTERNALS__;
};

beforeEach(() => {
  invoke.mockReset();
});

afterEach(() => {
  desktop(false);
  vi.restoreAllMocks();
});

describe("saveFile in the desktop app", () => {
  beforeEach(() => desktop(true));

  it("sends the bytes and the name to app_save_file, never a path, and returns where the file went", async () => {
    invoke.mockResolvedValue("/home/me/runs.csv");
    expect(await saveFile("runs.csv", "date,close\n")).toBe("/home/me/runs.csv");
    const [command, body, options] = invoke.mock.calls[0] as [string, Uint8Array, { headers: Record<string, string> }];
    expect(command).toBe("app_save_file");
    // TextEncoder may come from another realm than the test's Uint8Array, so the tag is checked, not instanceof.
    expect(Object.prototype.toString.call(body)).toBe("[object Uint8Array]");
    expect(new TextDecoder().decode(body)).toBe("date,close\n");
    expect(options).toEqual({ headers: { "X-Vt-File-Name": "runs.csv" } });
  });

  it("encodes a name the header could not carry", async () => {
    invoke.mockResolvedValue(null);
    await saveFile("Lợi nhuận 2026.csv", new Uint8Array([1, 2]));
    const options = invoke.mock.calls[0]?.[2] as { headers: Record<string, string> };
    expect(options.headers["X-Vt-File-Name"]).toBe("L%E1%BB%A3i%20nhu%E1%BA%ADn%202026.csv");
  });

  it("sends a Blob as its bytes", async () => {
    invoke.mockResolvedValue("/tmp/x.bin");
    await saveFile("x.bin", new Blob([new Uint8Array([0, 255, 7])]));
    expect([...(invoke.mock.calls[0]?.[1] as Uint8Array)]).toEqual([0, 255, 7]);
  });

  it("reads a cancel as null", async () => {
    invoke.mockResolvedValue(null);
    expect(await saveFile("runs.csv", "x")).toBeNull();
  });
});

describe("saveFile in a browser", () => {
  it("hands the file to the browser as a download of that name and calls the app for nothing", async () => {
    const made: Blob[] = [];
    const created = vi.fn((blob: Blob) => {
      made.push(blob);
      return "blob:x";
    });
    const revoked = vi.fn();
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: revoked });
    let clicked: HTMLAnchorElement | null = null;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked = this;
    });
    expect(await saveFile("runs.csv", "date,close\n", "text/csv")).toBe("runs.csv");
    expect(invoke).not.toHaveBeenCalled();
    const link = clicked as HTMLAnchorElement | null;
    expect(link?.download).toBe("runs.csv");
    expect(link?.getAttribute("href")).toBe("blob:x");
    expect(await made[0]?.text()).toBe("date,close\n");
    expect(made[0]?.type).toBe("text/csv");
    expect(revoked).toHaveBeenCalledWith("blob:x");
    expect(document.querySelector("a[download]")).toBeNull();
  });
});

describe("openExternal", () => {
  it("opens an allowed https page with the opener in the desktop app", async () => {
    desktop(true);
    invoke.mockResolvedValue(undefined);
    expect(await openExternal("https://github.com/EquitySI/vth-community/issues")).toBe(true);
    expect(invoke).toHaveBeenCalledWith("plugin:opener|open_url", { url: "https://github.com/EquitySI/vth-community/issues" });
  });

  it("opens an allowed page in a new tab, without an opener, in a browser", async () => {
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    expect(await openExternal("https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0")).toBe(true);
    expect(opened).toHaveBeenCalledWith("https://github.com/EquitySI/vth-oss/releases/tag/v0.2.0", "_blank", "noopener");
    expect(invoke).not.toHaveBeenCalled();
  });

  it("refuses a host that is not allowed, in the app and in a browser, and opens nothing", async () => {
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    const refused = [
      "https://example.com/",
      "http://github.com/EquitySI/vth",
      "https://github.com.evil.example/x",
      "https://github.com@evil.example/x",
      "https://user:pw@github.com/x",
      "https://github.com:8443/x",
      "https://raw.githubusercontent.com/x",
      "javascript:alert(1)",
      "/research/alphas",
      "not a url",
    ];
    for (const on of [true, false]) {
      desktop(on);
      for (const address of refused) {
        expect(await openExternal(address), address).toBe(false);
        expect(externalUrl(address), address).toBeNull();
      }
    }
    expect(invoke).not.toHaveBeenCalled();
    expect(opened).not.toHaveBeenCalled();
  });

  it("allows the hosts the desktop capability allows, and no other", () => {
    const here = dirname(fileURLToPath(import.meta.url));
    const path = resolve(here, "../../apps/desktop/src-tauri/capabilities/default.json");
    const capability = JSON.parse(readFileSync(path, "utf8")) as { permissions: unknown[] };
    const opener = capability.permissions.find(
      (entry): entry is { identifier: string; allow: { url: string }[] } =>
        typeof entry === "object" && entry !== null && (entry as { identifier?: string }).identifier === "opener:allow-open-url",
    );
    expect(opener?.allow.map((entry) => entry.url)).toEqual(EXTERNAL_HOSTS.map((host) => `https://${host}/*`));
  });
});
