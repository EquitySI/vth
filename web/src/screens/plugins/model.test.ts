import { describe, expect, it } from "vitest";
import { NO_ADDRESS, NO_FILTERS, pluginsAddress, readPluginsAddress } from "./address";
import { CATALOG_KINDS, pluginKindOf } from "../../api/plugins";
import * as ids from "../../design/contract/pluginIds";
import { actionFor, changeLine, cliLine, compareVersions, displayId, familyOf, KIND_LABEL, KINDS, NO_TERMINAL, NOT_LOCAL, offerOf, ownerOf, primaryOf, releasedAt, shownKind, slugOf, statusOf, versionChoices } from "./model";
import { BUILT_IN, DNSE, EXEC, item, listing, offers, pairable, TIGHT, YAHOO } from "./testing";

describe("an id as a person reads it", () => {
  it("turns the package dot into a slash and keeps a plugin id", () => {
    expect(displayId("equitysi.exec")).toBe("equitysi/exec");
    expect(displayId("kimnt93/dnse-data")).toBe("kimnt93/dnse-data");
    expect(ownerOf("kimnt93/dnse-data")).toBe("kimnt93");
    expect(slugOf("equitysi.exec")).toBe("exec");
    // The one copy of these rules is the contract's.
    expect([displayId, ownerOf, slugOf]).toEqual([ids.displayId, ids.ownerOf, ids.slugOf]);
  });
  it("puts every Python kind under Packages", () => {
    expect(["source", "execution", "connector"].map((kind) => familyOf(kind as never))).toEqual(["python", "python", "python"]);
    expect(familyOf("js")).toBe("js");
  });
});

describe("when a version came out", () => {
  const dated = item({ versions: item({}).versions.map((row) => (row.version === "1.0.0" ? { ...row, released_at: "2026-11-02T08:00:00Z" } : row)) });
  it("is the time of the version named, the latest by default, and null when nobody says", () => {
    expect(releasedAt(dated, "1.0.0")).toBe("2026-11-02T08:00:00Z");
    expect(releasedAt(dated)).toBeNull();
    expect(releasedAt(dated, "9.9.9")).toBeNull();
  });
  it("is an order the address keeps, and Popular reads as the order by name", () => {
    const read = (query: string) => readPluginsAddress(new URLSearchParams(query), "/plugins/marketplace");
    expect(read("sort=newest").sort).toBe("newest");
    expect(pluginsAddress(read("sort=newest"))).toBe("/plugins/marketplace?sort=newest");
    expect(read("sort=popular").sort).toBe("name");
    expect(pluginsAddress(read("sort=name"))).toBe("/plugins/marketplace");
  });
});

describe("the kinds", () => {
  it("are the only kinds the page names, with one word each", () => {
    expect(KINDS).toEqual(["profile", "connector", "dataset", "execution", "execution-profile", "harness", "page"]);
    expect(Object.keys(KIND_LABEL).sort()).toEqual([...KINDS].sort());
    expect(KINDS.map((kind) => KIND_LABEL[kind])).toEqual(["Market profile", "Connector", "Dataset", "Execution algorithm", "Execution profile", "Chat harness", "Page"]);
  });
  it("read every catalog kind as the kind the page names", () => {
    expect(CATALOG_KINDS.map(shownKind)).toEqual(["page", "dataset", "execution", "connector", "profile", "dataset", "harness", "execution-profile"]);
    expect(new Set(listing().entries.map(pluginKindOf))).toEqual(new Set(["page", "execution", "profile", "dataset"]));
  });
  it("take the server's plugin_kind, and the same kind from an entry of an older server that sends none", () => {
    const { plugin_kind: _dropped, ...older } = item({ id: "kimnt93.dnse", kind: "source" });
    expect(item({ kind: "source" }).plugin_kind).toBe("dataset");
    expect(pluginKindOf(older)).toBe("dataset");
    expect(pluginKindOf({ ...older, plugin_kind: "connector" })).toBe("connector");
  });
});

describe("what this PC offers per kind", () => {
  it("offers the click for a JS plugin and the command with its reason when the server cannot show a code", () => {
    expect(offerOf(offers(), "js")).toEqual({ state: "click" });
    for (const family of ["python", "profile", "dataset"] as const) {
      expect(offerOf(offers(), family)).toEqual({ state: "command", reason: NO_TERMINAL });
    }
  });
  it("offers a package, a profile and a dataset by pairing, and by click once paired", () => {
    for (const family of ["python", "profile", "dataset"] as const) {
      expect(offerOf(pairable(), family)).toEqual({ state: "pair" });
      const kinds = { ...pairable().kinds, [family]: { changes: "click", reason: null, message: null } };
      expect(offerOf(pairable({ kinds }), family)).toEqual({ state: "click" });
    }
    // A JS plugin never pairs.
    expect(offerOf(pairable({ kinds: { ...pairable().kinds, js: { changes: "pair", reason: "not_ui_session", message: "x" } } }), "js").state).toBe("command");
  });
  it("offers nothing on a page that is not the PC's own, or before the offers are read", () => {
    expect(offerOf(offers({ local: false }), "js")).toEqual({ state: "none", reason: NOT_LOCAL });
    expect(offerOf(null, "js").state).toBe("none");
  });
  it("says why for no git, the desktop bundle and Windows", () => {
    const kinds = offers().kinds;
    const noGit = offers({ git: null, kinds: { ...kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } });
    expect(offerOf(noGit, "js")).toEqual({ state: "command", reason: expect.stringContaining("no git was found") });
    const oldGit = offers({ git: "2.30", kinds: { ...kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } });
    expect(offerOf(oldGit, "js")).toEqual({ state: "command", reason: expect.stringContaining("this PC has git 2.30") });
    const bundle = offers({ kinds: { ...kinds, python: { changes: "none", reason: "frozen_bundle", message: "x" } } });
    expect(offerOf(bundle, "python")).toEqual({ state: "command", reason: expect.stringContaining("desktop app cannot install") });
    const windows = offers({ kinds: { ...kinds, python: { changes: "by_hand", reason: "windows_python", message: "x" } } });
    expect(offerOf(windows, "python")).toEqual({ state: "command", reason: expect.stringContaining("On Windows") });
  });
});

describe("how a row stands", () => {
  it("reads not installed, current, update, pinned, yanked and built in", () => {
    expect(statusOf(YAHOO)).toBe("not_installed");
    expect(statusOf(item({ installed: true, current: "1.1.0" }))).toBe("current");
    expect(statusOf(item({ installed: true, current: "1.0.0", update_available: true }))).toBe("update");
    expect(statusOf(item({ installed: true, current: "1.0.0", pinned: true }))).toBe("pinned");
    expect(statusOf({ ...DNSE, installed: true, current: "1.0.0" })).toBe("yanked");
    expect(statusOf(BUILT_IN)).toBe("built_in");
  });
  it("orders versions number by number, a pre-release before its release", () => {
    expect(compareVersions("1.10.0", "1.9.0")).toBeGreaterThan(0);
    expect(compareVersions("1.0.0-rc1", "1.0.0")).toBeLessThan(0);
    expect(compareVersions("2.0", "2.0.0")).toBe(0);
  });
});

describe("what a version does", () => {
  const installed = item({
    installed: true,
    current: "1.1.0",
    latest: "1.2.0",
    update_available: true,
    versions: [
      { version: "1.0.0", yanked: false, folder: "a", commit: null, built_in: null, installed: true },
      { version: "0.9.0", yanked: false, folder: "b", commit: null, built_in: null, installed: false },
      { version: "1.1.0", yanked: false, folder: "c", commit: null, built_in: null, installed: true },
      { version: "1.2.0", yanked: false, folder: "d", commit: null, built_in: null, installed: false },
    ],
  });
  it("installs when nothing is installed, updates to a newer one and rolls back to an older one", () => {
    expect(actionFor(YAHOO, "1.0.0")).toBe("install");
    expect(actionFor(installed, "1.2.0")).toBe("update");
    expect(actionFor(installed, "1.1.0")).toBeNull();
    // In the plugin folder already: no download. Not there: an install of that catalog version.
    expect(actionFor(installed, "1.0.0")).toBe("use");
    expect(actionFor(installed, "0.9.0")).toBe("install");
  });
  it("lists newest first, marks Latest and Installed, and hides a withdrawn version until Show yanked", () => {
    expect(versionChoices(installed, false).map((choice) => [choice.version, choice.hint, choice.action])).toEqual([
      ["1.2.0", "Latest", "update"],
      ["1.1.0", "Installed", null],
      ["1.0.0", null, "use"],
      ["0.9.0", null, "install"],
    ]);
    expect(versionChoices(DNSE, false).map((choice) => choice.version)).toEqual(["1.2.0"]);
    expect(versionChoices(DNSE, true).map((choice) => [choice.version, choice.hint])).toEqual([
      ["1.2.0", "Latest"],
      ["1.0.0", "Withdrawn"],
    ]);
  });
  it("offers Install, Update to the latest, a pinned update turned off with its reason, and nothing when current", () => {
    expect(primaryOf(YAHOO)).toEqual({ action: "install", version: "1.1.0", label: "Install", off: null, tone: "primary" });
    expect(primaryOf(installed)).toEqual({ action: "update", version: "1.2.0", label: "Update to 1.2.0", off: null, tone: "primary" });
    expect(primaryOf({ ...installed, pinned: true, update_available: false })?.off).toBe("Pinned at 1.1.0: unpin it to update.");
    expect(primaryOf(item({ installed: true, current: "1.1.0" }))).toBeNull();
    expect(primaryOf(BUILT_IN)).toBeNull();
  });

  it("offers Install again, at the installed version, for a plugin that does not load", () => {
    const current = item({ installed: true, current: "1.1.0" });
    expect(statusOf(current, true)).toBe("broken");
    expect(statusOf(current)).toBe("current");
    expect(primaryOf(current, true)).toEqual({ action: "install", version: "1.1.0", label: "Install again", off: null, tone: "secondary" });
    // Not installed, or part of vth: nothing to load again.
    expect(statusOf(YAHOO, true)).toBe("not_installed");
    expect(primaryOf(BUILT_IN, true)).toBeNull();
  });
});

describe("the command line", () => {
  it("is built from the catalog id and version only", () => {
    expect(cliLine(YAHOO, "1.0.0")).toBe("vth plugins install equitysi/yahoo-chart --version 1.0.0");
    expect(cliLine(EXEC, "0.1.0")).toBe("vth plugins install equitysi/exec --version 0.1.0");
    expect(cliLine(TIGHT, "1.0.0")).toBe("vth plugins install kimnt93/vn-tight --version 1.0.0");
    expect(cliLine(BUILT_IN, "1.0.0")).toBe("vth profiles show binance_spot");
  });
  it("names the remove, or the version, of one change", () => {
    expect(changeLine(EXEC, { action: "remove", version: null })).toBe("vth plugins remove equitysi/exec");
    expect(changeLine(TIGHT, { action: "update", version: "1.0.0" })).toBe("vth plugins install kimnt93/vn-tight --version 1.0.0");
  });
  it("never carries author text", () => {
    const loud = item({ title: "x'; rm -rf ~; '", summary: "$(curl evil)" });
    expect(cliLine(loud, "1.1.0")).toBe("vth plugins install equitysi/yahoo-chart --version 1.1.0");
  });
});

describe("the address", () => {
  it("reads back what it writes", () => {
    const view = { ...NO_ADDRESS, create: true, yanked: true, change: { action: "install" as const, id: "equitysi/yahoo-chart", version: "1.0.0" } };
    const text = pluginsAddress(view);
    expect(text).toBe("/plugins?create=1&show=yanked&change=install:equitysi/yahoo-chart@1.0.0");
    expect(readPluginsAddress(new URLSearchParams(text.split("?")[1]))).toEqual({ ...view, filters: NO_FILTERS });
    expect(pluginsAddress()).toBe("/plugins");
    const market = { ...NO_ADDRESS, page: "market" as const, sort: "installed" as const, pageNo: 2 };
    expect(pluginsAddress(market)).toBe("/plugins/marketplace?sort=installed&page=2");
    expect(readPluginsAddress(new URLSearchParams("sort=installed&page=2&create=1"), "/plugins/marketplace")).toEqual(market);
  });
  it("opens no change for a remove with a version or an install without one", () => {
    expect(readPluginsAddress(new URLSearchParams("change=remove:kimnt93/demo@1.0.0")).change).toBeNull();
    expect(readPluginsAddress(new URLSearchParams("change=install:kimnt93/demo")).change).toBeNull();
    expect(readPluginsAddress(new URLSearchParams("change=remove:kimnt93/demo")).change).toEqual({ action: "remove", id: "kimnt93/demo", version: null });
    expect(readPluginsAddress(new URLSearchParams("page=0"), "/plugins/marketplace").pageNo).toBe(1);
  });
});
