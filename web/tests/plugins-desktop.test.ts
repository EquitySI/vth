import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";

// The plugin calls in the desktop app (UX-08o): every read runs as a read-only `plugins` command of the allow-list, no
// call reaches `fetch` (the app has no REST API), and every change call is refused before anything runs. In a browser the
// calls stay REST. `isDesktop` is what the app's window says.

let desktop = true;
vi.mock("../src/api/desktop", () => ({ isDesktop: () => desktop }));

const plugins = await import("../src/api/plugins");
const { offerOf, DESKTOP_APP } = await import("../src/screens/plugins/model");

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string, details: Record<string, unknown> = {}): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message, details } });

let ran: string[][];
let answer: (argv: string[]) => Envelope;
const transport: Transport = {
  async run(argv) {
    ran.push(argv);
    return answer(argv);
  },
  stream() {
    throw new Error("no plugin call streams");
  },
};

const fetchSpy = vi.fn(async () => new Response("{}", { status: 200 }));

beforeEach(() => {
  desktop = true;
  ran = [];
  answer = () => ok({});
  setTransport(transport);
  vi.stubGlobal("fetch", fetchSpy);
  fetchSpy.mockClear();
});

afterEach(() => {
  setTransport(null);
  vi.unstubAllGlobals();
});

const b64 = (text: string) => btoa(text);

describe("the reads of the Plugins page", () => {
  it("run as `plugins catalog --kind all`, `plugins offers` and `plugins entry`, never over fetch", async () => {
    answer = (argv) => ok({ argv });
    await plugins.readCatalog();
    await plugins.readOffers();
    await plugins.readEntryText("equitysi/yahoo-chart", { version: "1.0.0" });
    expect(ran).toEqual([
      ["plugins", "catalog", "--kind", "all"],
      ["plugins", "offers"],
      ["plugins", "entry", "equitysi/yahoo-chart", "--version", "1.0.0"],
    ]);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("a failed read is the screen's error, with its command", async () => {
    answer = () => fail("DATA_ERROR", "catalog unavailable");
    await expect(plugins.readCatalog()).rejects.toMatchObject({ view: { code: "DATA_ERROR", message: "catalog unavailable", command: "plugins catalog" } });
  });

  it("reads a picture by its three parts and takes a PNG, JPEG or WebP only", async () => {
    answer = () => ok({ media: "image/png", size: 3, encoding: "base64", data: b64("png") });
    const blob = await plugins.readAsset("/api/v1/plugins/assets/default/abc123/plugins/x/cover.png");
    expect(ran).toEqual([["plugins", "asset", "default", "abc123", "plugins/x/cover.png"]]);
    expect(blob.type).toBe("image/png");
    expect(await blob.text()).toBe("png");
    answer = () => ok({ media: "image/svg+xml", size: 3, encoding: "base64", data: b64("svg") });
    await expect(plugins.readAsset("/api/v1/plugins/assets/default/abc123/x.svg")).rejects.toMatchObject({ view: { code: "INVALID" } });
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});

describe("a change in the desktop app", () => {
  it("is refused before anything runs: prepare, apply, its job, pin, pair and confirm", async () => {
    const calls = [
      () => plugins.prepareChange({ kind: "js", action: "install", name: "equitysi/yahoo-chart" }),
      () => plugins.applyChange("c_1"),
      () => plugins.readJob("j_1"),
      () => plugins.pinPlugin("equitysi/yahoo-chart", "1.0.0"),
      () => plugins.pairSession(),
      () => plugins.confirmSession("123456"),
    ];
    for (const call of calls) {
      await expect(call()).rejects.toMatchObject({ view: { code: "FORBIDDEN", problems: [{ field: "reason", message: "desktop_app" }] } });
    }
    expect(ran).toEqual([]);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("the page shows the terminal command for every kind `plugins offers` gives as terminal", () => {
    const offer = { changes: "terminal" as const, reason: "desktop_app", message: "type it in a terminal" };
    const offers = {
      schema: "vt.plugins.changes.v1" as const,
      local: true,
      install_mode: "editable",
      git: "2.45",
      kinds: { js: offer, python: offer, profile: offer, dataset: offer },
      ui_session: { paired: false, expires_at: null, can_pair: false },
      confirm_seconds: 120,
    };
    for (const family of ["js", "python", "profile", "dataset"] as const) {
      expect(offerOf(offers, family)).toEqual({ state: "command", reason: DESKTOP_APP });
    }
  });
});

describe("a JS plugin's tab", () => {
  it("lists the installed plugins with `plugins js-list`, each item with its id", async () => {
    answer = () =>
      ok({ changes: "terminal", cli: "vth", items: [{ name: "probe", version: "1.0.0" }], installed: [{ plugin_id: "someone/probe" }], reviews: [] });
    const listing = await plugins.listJsPluginsView();
    expect(ran).toEqual([["plugins", "js-list"]]);
    expect(listing.schema).toBe("vt.plugins.js.list.v1");
    expect(listing.items[0]?.id).toBe("someone/probe");
  });

  it("reads the plugin's files with `plugins js-file`: its page as text and an image as a data address", async () => {
    answer = (argv) => ok({ media: argv[4] === "logo.png" ? "image/png" : "text/html", size: 4, encoding: "base64", data: b64(argv[4] === "logo.png" ? "PNG!" : "<p>hi</p>") });
    expect(await plugins.readPluginText("/plugins-static/someone/probe/folder/index.html")).toBe("<p>hi</p>");
    expect(await plugins.readPluginData("/plugins-static/someone/probe/abc123/logo.png")).toBe(`data:image/png;base64,${b64("PNG!")}`);
    expect(ran).toEqual([
      ["plugins", "js-file", "someone/probe", "folder", "index.html"],
      ["plugins", "js-file", "someone/probe", "abc123", "logo.png"],
    ]);
    await expect(plugins.readPluginText("/elsewhere/x.js")).rejects.toThrow(/not a file of an installed plugin/);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("reads datasets and history with the host's codes: a refused read keeps PERMISSION or INVALID", async () => {
    answer = (argv) =>
      argv[1] === "js-datasets"
        ? fail("CONFIG_ERROR", "this plugin's manifest does not ask for market.read", { host_code: "PERMISSION" })
        : fail("CONFIG_ERROR", "a symbol is not one of the dataset's symbols", { host_code: "INVALID" });
    await expect(plugins.jsDatasets("someone/probe")).rejects.toMatchObject({ code: "PERMISSION" });
    await expect(plugins.jsHistory("someone/probe", { dataset: "btc_1d", symbols: ["ZZZ"] })).rejects.toMatchObject({ code: "INVALID" });
    answer = () => fail("DATA_ERROR", "dataset 'gone' does not exist");
    await expect(plugins.jsHistory("someone/probe", { dataset: "gone" })).rejects.toMatchObject({ code: "NOT_FOUND" });
    expect(ran.at(-2)).toEqual(["plugins", "js-history", "someone/probe", "--dataset", "btc_1d", "--symbols", "ZZZ"]);
  });

  it("gives the columns of `plugins js-history` and its datasets", async () => {
    const columns = { id: "someone/probe", datetime: ["2024-01-01T00:00:00Z"], symbol: ["BTC"], open: [1], high: [2], low: [0.5], close: [1.5], volume: [10] };
    answer = (argv) => (argv[1] === "js-history" ? ok(columns) : ok({ id: "someone/probe", datasets: [{ id: "btc_1d" }] }));
    expect(await plugins.jsDatasets("someone/probe")).toEqual([{ id: "btc_1d" }]);
    const bars = await plugins.jsHistory("someone/probe", { dataset: "btc_1d", start: "2024-01-01", end: "2024-02-01", limit: 10 });
    expect(bars).toEqual({ datetime: columns.datetime, symbol: ["BTC"], open: [1], high: [2], low: [0.5], close: [1.5], volume: [10] });
    expect(ran.at(-1)).toEqual(["plugins", "js-history", "someone/probe", "--dataset", "btc_1d", "--start", "2024-01-01", "--end", "2024-02-01", "--limit", "10"]);
  });
});

describe("in a browser", () => {
  it("the calls stay REST and run no command", async () => {
    desktop = false;
    fetchSpy.mockImplementation(async () => new Response(JSON.stringify({ schema: "vt.plugins.changes.v1" }), { status: 200 }));
    await plugins.readOffers();
    expect(fetchSpy).toHaveBeenCalledWith("/api/v1/plugins/changes", expect.objectContaining({ credentials: "same-origin" }));
    expect(ran).toEqual([]);
  });
});
