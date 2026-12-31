import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CatalogItem, JsPluginItem, PluginsApi } from "../src/api/plugins";
import { movedPluginsAddress, NO_FILTERS, pluginsAddress, readPluginsAddress } from "../src/screens/plugins/address";
import { PLUGIN_COMMANDS, PLUGIN_RULES, TEMPLATE_HOLDS } from "../src/screens/plugins/createPlugin";
import { installedCount } from "../src/screens/plugins/installed";
import type { InstalledRow } from "../src/screens/plugins/model";
import { checkedOf } from "../src/screens/plugins/news";
import { pageOf, sortItems } from "../src/screens/plugins/Market";
import { Plugins } from "../src/screens/plugins/Plugins";
import { DNSE, EXEC, fakeApi, item, listing, offers, SHA, TIGHT, YAHOO } from "../src/screens/plugins/testing";
import { missing, textsOf } from "./i18n-words";

// The states of the plugins page (every installed plugin, with the create-plugin panel) and of the marketplace (every entry of
// the catalog as a card) that the design draws: loading, slow, error, empty, the list, refreshed from outside, the panel
// open, its commands copied, filtered, no result, official or community only, installed only, the order, many pages.

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function Where() {
  const location = useLocation();
  return <p data-testid="where">{`${location.pathname}${location.search}`}</p>;
}

type Installed = () => Promise<InstalledRow[]>;

function Harness({ api, copy, installed }: { api: PluginsApi; copy: (text: string) => void; installed: Installed }) {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <Plugins
        api={api}
        now={() => new Date().toISOString()}
        copy={copy}
        installed={installed}
        address={readPluginsAddress(new URLSearchParams(location.search), location.pathname)}
        navigate={(address, options) => void navigate(address, options)}
      />
      <Where />
    </>
  );
}

function view(api: PluginsApi, at = "/plugins", installed: Installed = async () => []) {
  const copy = vi.fn();
  const result = render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} copy={copy} installed={installed} />
    </MemoryRouter>,
  );
  return { copy, ...result };
}

const where = () => screen.getByTestId("where").textContent;
const cards = () => screen.queryAllByRole("article");
const never = () => new Promise<never>(() => undefined);
const INSTALLED_YAHOO = { ...YAHOO, installed: true, current: "1.1.0", versions: YAHOO.versions.map((row) => ({ ...row, installed: row.version === "1.1.0" })) };

const HELD_DNSE = { ...DNSE, installed: true, current: "1.2.0" };

function many(count: number): CatalogItem[] {
  return Array.from({ length: count }, (_, at) => {
    const n = String(at + 1).padStart(2, "0");
    return item({ id: `equitysi/plugin-${n}`, name: `plugin-${n}`, title: `Plugin ${n}`, cover: null });
  });
}

describe("the plugins page", () => {
  it("draws the table skeleton while the catalog loads, and says it is slow after ten seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi();
    api.catalog.mockImplementation(never);
    view(api);
    expect(screen.getByRole("status", { name: "Loading the plugins" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Refresh" })).toBeNull();
    expect(screen.queryByText("Still working...")).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(10_000);
    });
    expect(screen.getByText("Still working...")).toBeInTheDocument();
  });

  it("says the plugins did not load, and Try again reads them again", async () => {
    const api = fakeApi();
    api.catalog.mockRejectedValueOnce(new Error("The server did not answer"));
    view(api);
    expect(await screen.findByText("The plugins did not load")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Try again/ }));
    expect(await screen.findByText("Yahoo chart")).toBeInTheDocument();
    expect(api.catalog).toHaveBeenCalledTimes(2);
  });

  it("opens the marketplace in its place while nothing is installed, and only from the plain address", async () => {
    view(fakeApi());
    expect(await screen.findByRole("heading", { level: 1, name: "Marketplace" })).toBeInTheDocument();
    expect(where()).toBe("/plugins/marketplace");
    for (const at of ["/plugins?create=1", "/plugins?show=yanked"]) {
      cleanup();
      view(fakeApi(), at);
      expect(await screen.findByText("Nothing is installed yet")).toBeInTheDocument();
      expect(where()).toBe(at);
    }
    cleanup();
    view(fakeApi({ catalog: listing([{ ...YAHOO, installed: true, current: "1.1.0" }]) }));
    expect(await screen.findByText("1 installed")).toBeInTheDocument();
    expect(where()).toBe("/plugins");
  });

  it("says nothing is installed and points to the marketplace, also on an empty catalog", async () => {
    view(fakeApi({ catalog: listing([]) }), "/plugins?create=1");
    expect(await screen.findByText("No plugin is installed")).toBeInTheDocument();
    expect(screen.getByText("Nothing is installed yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open the Marketplace" }));
    expect(where()).toBe("/plugins/marketplace");
  });

  it("lists the installed plugins of every kind and no other, counts them and leads to the marketplace", async () => {
    view(fakeApi({ catalog: listing([INSTALLED_YAHOO, DNSE, { ...EXEC, installed: true, current: "0.1.0" }, TIGHT]) }));
    expect(await screen.findByText("Yahoo chart")).toBeInTheDocument();
    expect(screen.getByText("Execution algorithms")).toBeInTheDocument();
    expect(screen.queryByText("DNSE data")).toBeNull();
    expect(screen.queryByText("VN tight")).toBeNull();
    expect(await screen.findByText("2 installed")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Plugins" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Marketplace" }));
    expect(where()).toBe("/plugins/marketplace");
  });

  it("reads the catalog again on Check for updates, and the catalog and the offers on Refresh", async () => {
    const api = fakeApi({ catalog: listing([INSTALLED_YAHOO]) });
    view(api);
    await screen.findByText("Yahoo chart");
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    await waitFor(() => expect(api.catalog).toHaveBeenCalledTimes(2));
    expect(api.offers).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(api.catalog).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(api.offers).toHaveBeenCalledTimes(2));
  });

  it("says which plugin was installed outside the page once the catalog is read again, until Dismiss", async () => {
    const api = fakeApi();
    api.catalog.mockResolvedValueOnce(listing([YAHOO, HELD_DNSE])).mockResolvedValue(listing([INSTALLED_YAHOO, HELD_DNSE]));
    view(api);
    await screen.findByText("DNSE data");
    expect(screen.queryByText(/^Refreshed:/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByText("Refreshed: yahoo-chart is installed")).toBeInTheDocument();
    expect(screen.getByText("It was installed outside this page and has its own tab in the left bar.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/^Refreshed:/)).toBeNull();
  });
});

// Where a person is after Done, whichever comes first: Done or the list read again after the change.
describe("the page after a change that ended", () => {
  /** Follows the change in `at` to its end. The list read after it is `after`: it waits for `answer()` when `held`. */
  async function ended(at: string, main: RegExp, before: CatalogItem[], after: CatalogItem[], held: boolean) {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi({ catalog: listing(before) });
    view(api, at);
    const button = await screen.findByRole("button", { name: main });
    let answer = () => undefined as void;
    api.catalog.mockImplementation(held ? () => new Promise((done) => void (answer = () => done(listing(after)))) : async () => listing(after));
    const read = api.catalog.mock.calls.length;
    fireEvent.click(button);
    await waitFor(() => expect(api.apply).toHaveBeenCalledTimes(1));
    await act(async () => void (await vi.advanceTimersByTimeAsync(1_100)));
    await waitFor(() => expect(api.catalog.mock.calls.length).toBeGreaterThan(read));
    return { done: () => act(async () => void fireEvent.click(screen.getByRole("button", { name: "Done" }))), answer: () => act(async () => answer()) };
  }
  const install = (held: boolean) => ended("/plugins?change=install:equitysi/yahoo-chart@1.1.0", /^Install yahoo-chart 1\.1\.0/, [YAHOO], [INSTALLED_YAHOO], held);
  const remove = (held: boolean) => ended("/plugins?change=remove:equitysi/yahoo-chart", /^Remove yahoo-chart$/, [INSTALLED_YAHOO], [YAHOO], held);

  it("stays on the list after the first install, also while the list is still read again", async () => {
    const late = await install(true);
    await late.done();
    // The numbers of before the install say that nothing is installed: they do not count.
    expect(where()).toBe("/plugins");
    await late.answer();
    expect(await screen.findByText("1 installed")).toBeInTheDocument();
    expect(where()).toBe("/plugins");
    cleanup();
    await (await install(false)).done();
    expect(await screen.findByText("1 installed")).toBeInTheDocument();
    expect(where()).toBe("/plugins");
  });

  it("is the marketplace after the last plugin was removed, whichever comes first", async () => {
    const late = await remove(true);
    await late.done();
    expect(where()).toBe("/plugins");
    await late.answer();
    await waitFor(() => expect(where()).toBe("/plugins/marketplace"));
    cleanup();
    await (await remove(false)).done();
    await waitFor(() => expect(where()).toBe("/plugins/marketplace"));
  });
});

// The hash of the index file, as the server gives it: 64 characters, where a commit has 40.
const FILE_HASH = "92ba36a4".repeat(8);
const row = (over: Partial<InstalledRow>): InstalledRow => ({ name: "kimnt93/vn-tight", installed: true, ...over });
const hostedPage = (id: string): JsPluginItem => ({ id, name: id, title: id, version: "1.0.0", commit: null, entry: "index.html", icon: "chart", host_api: 1, permissions: [], connect: [], sends: "", status: "ok", error: null }) as unknown as JsPluginItem;

describe("the first line of the plugins page", () => {
  it("counts a page and a profile that were installed by address, with none from the catalog", async () => {
    const api = fakeApi({ catalog: listing([YAHOO, DNSE]) });
    api.installedJs.mockResolvedValue([hostedPage("someone/board")]);
    view(api, "/plugins", async () => [row({ name: "someone/my-market" }), row({ name: "vector-trading-exec", installed: false })]);
    expect(await screen.findByText("2 installed")).toBeInTheDocument();
    expect(screen.queryByText("Nothing is installed yet")).toBeNull();
  });

  it("counts the connectors that were installed from the catalog, with no page among them", async () => {
    const connectors = ["dnse", "binance"].map((name) => ({ ...item({ id: `equitysi/${name}`, name, title: name, cover: null }), kind: "connector" as const, installed: true, current: "1.0.0" }));
    const api = fakeApi({ catalog: listing([YAHOO, ...connectors]) });
    view(api, "/plugins", async () => [row({ name: "equitysi/dnse" }), row({ name: "equitysi/binance" })]);
    expect(await screen.findByText("2 installed")).toBeInTheDocument();
    expect(screen.queryByText("Nothing is installed yet")).toBeNull();
    // The list of vth may not name them yet: the catalog alone is enough.
    expect(installedCount(connectors, [], [])).toBe(2);
  });

  it("counts a plugin once that the catalog, the host and the list of vth all have", async () => {
    const api = fakeApi({ catalog: listing([INSTALLED_YAHOO, { ...TIGHT, installed: true, current: "1.0.0" }, { ...EXEC, installed: true, current: "0.1.0" }]) });
    api.installedJs.mockResolvedValue([hostedPage(YAHOO.id)]);
    // A package has a row per entry point group, and an old one keeps its pip name.
    const exec = row({ name: "vector-trading-exec", owner: "equitysi", slug: "exec" });
    view(api, "/plugins", async () => [row({}), exec, exec]);
    expect(await screen.findByText("3 installed")).toBeInTheDocument();
  });

  it("says no number and not Nothing while the installed list loads, and when it could not be read", async () => {
    const quiet = async (api: PluginsApi, installed?: Installed) => {
      api.catalog = async () => listing([INSTALLED_YAHOO]);
      view(api, "/plugins", installed);
      await screen.findByText("Yahoo chart");
      await act(async () => undefined);
      expect(screen.queryByText("Nothing is installed yet")).toBeNull();
      expect(screen.queryByText(/^\d+ installed$/)).toBeNull();
      cleanup();
    };
    await quiet(fakeApi(), never);
    await quiet(fakeApi(), async () => Promise.reject(new Error("no answer")));
    const loading = fakeApi();
    loading.installedJs.mockImplementation(never);
    await quiet(loading);
    const failed = fakeApi();
    failed.installedJs.mockRejectedValue(new Error("no answer"));
    await quiet(failed);
    expect(installedCount([], [], null)).toBeNull();
    expect(installedCount([], [], [])).toBe(0);
  });

  it("names the commit of the catalog by its first seven characters", async () => {
    view(fakeApi());
    expect(await screen.findByText("at commit")).toBeInTheDocument();
    expect(screen.getByText(SHA.slice(0, 7))).toBeInTheDocument();
  });

  it("leaves the words and the value out without a commit, and never shows the hash of the file", async () => {
    const catalog = { ...listing(), revision: FILE_HASH };
    view(fakeApi({ catalog }));
    // The sentence that says where plugins come from names it, and so does the line of the last check.
    expect(await screen.findAllByText("https://github.com/EquitySI/vth-community")).toHaveLength(2);
    expect(screen.queryByText("at commit")).toBeNull();
    expect(document.body.textContent).not.toContain(FILE_HASH.slice(0, 7));
    expect(checkedOf(catalog, new Date()).commit).toBeNull();
  });
});

describe("the create-plugin panel", () => {
  it("opens on New plugin into the address, and closes the same way", async () => {
    view(fakeApi({ catalog: listing([{ ...YAHOO, installed: true, current: "1.1.0" }]) }));
    await screen.findByText("Yahoo chart");
    expect(screen.queryByRole("heading", { name: "Create a plugin" })).toBeNull();
    const button = screen.getByRole("button", { name: "New plugin" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(button);
    expect(where()).toBe("/plugins?create=1");
    expect(screen.getByRole("heading", { name: "Create a plugin" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New plugin" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(where()).toBe("/plugins");
    expect(screen.queryByRole("heading", { name: "Create a plugin" })).toBeNull();
  });

  it("shows the layout and the dist folder of the Vite template, what is not there yet, the commands and the rules", async () => {
    const api = fakeApi();
    api.catalog.mockImplementation(never);
    view(api, "/plugins?create=1");
    // The panel needs nothing from the server: it shows while the list still loads.
    const panel = screen.getByRole("heading", { name: "Create a plugin" }).closest("section") ?? document.body;
    expect(panel.textContent).toContain("vite.config.ts    the build: base ./, one chunk, a classic script, CSS assets as data: URLs");
    // The build output of _template/plugin-vite: the entry, its one script and style sheet, and the manifest.
    expect(panel.textContent).toContain("dist/             what the build writes and vth installs");
    for (const file of ["index.html", "main.js", "style.css", "vth-plugin.json"]) expect(panel.textContent).toContain(`    ${file}`);
    expect(panel.textContent).not.toContain("inlined");
    expect(within(panel as HTMLElement).getByText("Works today")).toBeInTheDocument();
    expect(within(panel as HTMLElement).getAllByText("Not available yet").length).toBe(5);
    for (const command of PLUGIN_COMMANDS) {
      expect(within(panel as HTMLElement).getByText(command.command)).toBeInTheDocument();
    }
    for (const rule of PLUGIN_RULES) {
      expect(within(panel as HTMLElement).getByText(rule.text)).toBeInTheDocument();
    }
    expect(screen.getByText("Check with the plugin checker before installing")).toBeInTheDocument();
    expect(screen.queryByText(/^npm create/)).toBeNull();
  });

  it("copies a command and marks it copied, running nothing", async () => {
    const api = fakeApi();
    const { copy } = view(api, "/plugins?create=1");
    await screen.findByText("No plugin is installed");
    fireEvent.click(screen.getByRole("button", { name: /^Copy Install the build on this PC/ }));
    // By its id <owner>/<name>: a bare name would install as equitysi/<name>.
    expect(copy).toHaveBeenCalledWith("vth plugins js-install your-login/my-page --path dist");
    expect(await screen.findByRole("button", { name: /^Copied/ })).toBeInTheDocument();
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("asks which of the kinds to create, in two groups, and says what the template of each holds", () => {
    const api = fakeApi();
    api.catalog.mockImplementation(never);
    view(api, "/plugins?create=1");
    const choice = screen.getByRole("group", { name: "What will you create?" });
    const words = (label: string) => within(within(choice).getByRole("group", { name: label })).getAllByRole("radio").map((one) => (one as HTMLInputElement).value);
    expect(words("No Python code")).toEqual(["profile", "execution-profile", "page"]);
    expect(words("Python code")).toEqual(["connector", "dataset", "execution", "harness"]);
    for (const line of Object.values(TEMPLATE_HOLDS)) expect(within(choice).getByText(line)).toBeInTheDocument();
    expect(within(choice).getByRole("radio", { name: /^Page/ })).toBeChecked();
  });

  it.each([
    ["profile", "Market profile"],
    ["connector", "Connector"],
    ["dataset", "Dataset"],
    ["execution", "Execution algorithm"],
    ["execution-profile", "Execution profile"],
    ["harness", "Chat harness"],
    ["page", "Page"],
  ])("gives the two commands of the template of %s, and the Vite part for a page only", async (kind, word) => {
    const api = fakeApi();
    const { copy } = view(api, "/plugins?create=1");
    await screen.findByText("No plugin is installed");
    if (kind !== "page") {
      fireEvent.click(screen.getByRole("radio", { name: new RegExp(`^${word}`) }));
      expect(where()).toBe(`/plugins?create=1&kind=${kind}`);
    }
    const lines = [`make new TYPE=${kind} OWNER=your-login SLUG=my-${kind}`, `make check TYPE=${kind} ENTRY=${kind}/your-login/my-${kind}`];
    for (const line of lines) expect(screen.getByText(line)).toBeInTheDocument();
    expect(screen.getAllByText(/^make /)).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /^Copy Copy the template to your own folder/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Copy Check it before you share it/ }));
    expect(copy.mock.calls.map(([text]) => text)).toEqual(lines);
    expect(screen.queryAllByText("npm run build")).toHaveLength(kind === "page" ? 1 : 0);
    expect(screen.queryAllByRole("heading", { name: "The project layout" })).toHaveLength(kind === "page" ? 1 : 0);
  });

  it("opens at the kind of the address, and at a page when it names none or several", async () => {
    for (const [at, kind] of [["/plugins?create=1&kind=connector", "connector"], ["/plugins?create=1", "page"], ["/plugins?create=1&kind=profile,dataset", "page"]] as const) {
      view(fakeApi(), at);
      expect(screen.getByText(`make new TYPE=${kind} OWNER=your-login SLUG=my-${kind}`)).toBeInTheDocument();
      expect(where()).toBe(at);
      cleanup();
    }
    view(fakeApi(), "/plugins?create=1&kind=connector");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(where()).toBe("/plugins?kind=connector");
  });
});

describe("the marketplace", () => {
  it("draws card skeletons while it loads, and says it did not load on an error", async () => {
    const api = fakeApi();
    api.catalog.mockImplementation(never);
    const { unmount } = view(api, "/plugins/marketplace");
    expect(screen.getByRole("status", { name: "Loading the marketplace" })).toBeInTheDocument();
    unmount();
    const failing = fakeApi();
    failing.catalog.mockRejectedValue(new Error("The server did not answer"));
    view(failing, "/plugins/marketplace");
    expect(await screen.findByText("The marketplace did not load")).toBeInTheDocument();
  });

  it("shows every entry of the catalog as a card, with its count, and Plugins goes back", async () => {
    view(fakeApi({ catalog: listing([INSTALLED_YAHOO, DNSE, EXEC, TIGHT]) }), "/plugins/marketplace");
    await screen.findByText("Execution algorithms");
    expect(screen.getByRole("heading", { level: 1, name: "Marketplace" })).toBeInTheDocument();
    expect(cards().length).toBe(4);
    expect(screen.getByText("4 entries, 1 installed")).toBeInTheDocument();
    expect(screen.getAllByText("Adds its own tab to the left bar").length).toBe(2);
    expect(within(screen.getByText("Yahoo chart").closest("article") as HTMLElement).getByText("Installed 1.1.0")).toBeInTheDocument();
    expect(within(screen.getByText("DNSE data").closest("article") as HTMLElement).getByText("Not installed")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Plugins" }));
    expect(where()).toBe("/plugins");
  });

  it("finds a plugin by its full id, its name, its title and its owner", async () => {
    view(fakeApi(), "/plugins/marketplace");
    await screen.findByText("Yahoo chart");
    for (const [asked, title] of [["equitysi/yahoo-chart", "Yahoo chart"], ["yahoo-chart", "Yahoo chart"], ["Yahoo ch", "Yahoo chart"], ["equitysi/exec", "Execution algorithms"]] as const) {
      fireEvent.change(screen.getByRole("searchbox", { name: "Search the marketplace" }), { target: { value: asked } });
      expect(cards().map((card) => within(card).getByRole("heading").textContent)).toEqual([title]);
    }
    fireEvent.change(screen.getByRole("searchbox", { name: "Search the marketplace" }), { target: { value: "kimnt93" } });
    expect(cards()).toHaveLength(2);
  });

  it("filters by the search into the address, and a search with no result offers to clear it", async () => {
    view(fakeApi(), "/plugins/marketplace");
    await screen.findByText("Yahoo chart");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search the marketplace" }), { target: { value: "dnse" } });
    expect(where()).toBe("/plugins/marketplace?q=dnse");
    expect(cards().length).toBe(1);
    expect(screen.getByText("1 of 6")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search the marketplace" }), { target: { value: "nothing at all" } });
    expect(cards().length).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(where()).toBe("/plugins/marketplace");
    expect(cards().length).toBe(6);
  });

  it("shows the community or the official entries only", async () => {
    view(fakeApi(), "/plugins/marketplace");
    await screen.findByText("Yahoo chart");
    fireEvent.click(screen.getByRole("radio", { name: "Community" }));
    expect(where()).toBe("/plugins/marketplace?source=community");
    expect(cards().map((card) => within(card).getByRole("heading").textContent)).toEqual(["DNSE data", "VN tight"]);
    fireEvent.click(screen.getByRole("radio", { name: "Official" }));
    expect(cards().length).toBe(4);
  });

  it("keeps one kind, or the installed entries only", async () => {
    view(fakeApi({ catalog: listing([INSTALLED_YAHOO, DNSE, EXEC, TIGHT]) }), "/plugins/marketplace?kind=profile");
    await screen.findByText("VN tight");
    expect(cards().length).toBe(1);
    cleanup();
    view(fakeApi({ catalog: listing([INSTALLED_YAHOO, DNSE, EXEC, TIGHT]) }), "/plugins/marketplace");
    await screen.findByText("VN tight");
    fireEvent.click(screen.getByRole("checkbox", { name: "Installed only" }));
    expect(where()).toBe("/plugins/marketplace?installed=1");
    expect(cards().length).toBe(1);
    expect(screen.getByText("Yahoo chart")).toBeInTheDocument();
  });

  it("orders by name, or what is installed first", async () => {
    view(fakeApi({ catalog: listing([YAHOO, { ...DNSE, title: "Zeta data" }, { ...TIGHT, installed: true, current: "1.0.0" }]) }), "/plugins/marketplace");
    await screen.findByText("Zeta data");
    const titles = () => cards().map((card) => within(card).getByRole("heading").textContent);
    expect(titles()).toEqual(["VN tight", "Yahoo chart", "Zeta data"]);
    fireEvent.click(screen.getByRole("button", { name: /^Sort/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Installed first" }));
    expect(where()).toBe("/plugins/marketplace?sort=installed");
    expect(titles()[0]).toBe("VN tight");
    expect(sortItems([YAHOO, { ...DNSE, installed: true }], "installed").map((row) => row.id)).toEqual([DNSE.id, YAHOO.id]);
  });

  const dated = (one: CatalogItem, at: string | null): CatalogItem => ({ ...one, versions: one.versions.map((row) => ({ ...row, released_at: row.version === one.latest ? at : null })) });

  it("orders by the newest release, then the entries without a date by title", async () => {
    const rows = [dated(YAHOO, "2026-12-10T08:00:00Z"), dated(DNSE, "2026-12-28T08:00:00Z"), dated(TIGHT, null), EXEC];
    view(fakeApi({ catalog: listing(rows) }), "/plugins/marketplace");
    await screen.findByText("Yahoo chart");
    const titles = () => cards().map((card) => within(card).getByRole("heading").textContent);
    expect(titles()).toEqual(["DNSE data", "Execution algorithms", "VN tight", "Yahoo chart"]);
    fireEvent.click(screen.getByRole("button", { name: /^Sort/ }));
    expect(screen.getAllByRole("menuitemcheckbox").map((one) => one.textContent)).toEqual(["Newest", "Name", "Installed first"]);
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Newest" }));
    expect(where()).toBe("/plugins/marketplace?sort=newest");
    expect(titles()).toEqual(["DNSE data", "Yahoo chart", "Execution algorithms", "VN tight"]);
    expect(screen.getByRole("button", { name: /^Sort/ })).toHaveTextContent("Sort: Newest");
    // The date of an older version does not count, and entries of one moment are by title.
    const old = { ...TIGHT, versions: [{ ...TIGHT.versions[0]!, version: "0.9.0", released_at: "2027-01-01T00:00:00Z" }, ...TIGHT.versions] };
    const same = "2026-12-01T00:00:00Z";
    expect(sortItems([old, dated(YAHOO, same), dated(DNSE, same)], "newest").map((row) => row.id)).toEqual([DNSE.id, YAHOO.id, TIGHT.id]);
  });

  it("offers no Newest without a date, and shows an address that asks for it, or for Popular, by name", async () => {
    for (const sort of ["newest", "popular"]) {
      view(fakeApi({ catalog: listing([YAHOO, { ...DNSE, title: "Zeta data" }, TIGHT]) }), `/plugins/marketplace?sort=${sort}`);
      await screen.findByText("Zeta data");
      expect(cards().map((card) => within(card).getByRole("heading").textContent)).toEqual(["VN tight", "Yahoo chart", "Zeta data"]);
      const button = screen.getByRole("button", { name: /^Sort/ });
      expect(button).toHaveTextContent("Sort: Name");
      fireEvent.click(button);
      expect(screen.getAllByRole("menuitemcheckbox").map((one) => one.textContent)).toEqual(["Name", "Installed first"]);
      cleanup();
    }
  });

  it("pages a large catalog 24 cards at a time", async () => {
    view(fakeApi({ catalog: listing(many(30)) }), "/plugins/marketplace");
    await screen.findByText("Plugin 01");
    expect(cards().length).toBe(24);
    expect(screen.getByText("Showing 1 to 24 of 30")).toBeInTheDocument();
    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(where()).toBe("/plugins/marketplace?page=2");
    expect(cards().length).toBe(6);
    expect(screen.getByText("Showing 25 to 30 of 30")).toBeInTheDocument();
    expect(pageOf(many(30), 9).page).toBe(2);
  });

  it("opens an installed JS plugin in its own tab, and any other card at its detail", async () => {
    view(fakeApi({ catalog: listing([INSTALLED_YAHOO, DNSE]) }), "/plugins/marketplace");
    await screen.findByText("Yahoo chart");
    fireEvent.click(screen.getByRole("button", { name: "Open yahoo-chart" }));
    expect(where()).toBe("/plugins/equitysi/yahoo-chart");
  });
});

describe("the old addresses", () => {
  it("send the JS tab to the plugins page and every other tab and filter to the marketplace", () => {
    expect(movedPluginsAddress("/plugins", "")).toBeNull();
    expect(movedPluginsAddress("/plugins", "?create=1")).toBeNull();
    expect(movedPluginsAddress("/plugins/marketplace", "?tab=js")).toBeNull();
    expect(movedPluginsAddress("/plugins", "?tab=js")).toBe("/plugins");
    expect(movedPluginsAddress("/plugins", "?tab=js&item=equitysi/yahoo-chart")).toBe("/plugins?item=equitysi/yahoo-chart");
    expect(movedPluginsAddress("/plugins", "?tab=python")).toBe("/plugins/marketplace?kind=connector,dataset,execution");
    expect(movedPluginsAddress("/plugins", "?tab=profile")).toBe("/plugins/marketplace?kind=profile");
    expect(movedPluginsAddress("/plugins", "?tab=dataset")).toBe("/plugins/marketplace?kind=dataset");
    expect(movedPluginsAddress("/plugins", "?tab=all&tier=community&q=dnse")).toBe("/plugins/marketplace?q=dnse&source=community");
  });

  it.each([
    // Only the five names: the list, filtered.
    ["?kind=dataset", null],
    ["?kind=dataset,page", null],
    ["?kind=profile,connector,dataset,execution,page", null],
    ["?create=1&kind=connector", null],
    ["?item=equitysi/yahoo-chart&kind=page", null],
    // A filter of the marketplace, a tab or a kind of before.
    ["?kind=js", "/plugins/marketplace?kind=page"],
    ["?kind=source", "/plugins/marketplace?kind=dataset"],
    ["?kind=dataset,js", "/plugins/marketplace?kind=dataset,page"],
    ["?kind=dataset&tier=official", "/plugins/marketplace?kind=dataset&source=official"],
    ["?source=community", "/plugins/marketplace?source=community"],
    ["?kind=profile&source=community", "/plugins/marketplace?kind=profile&source=community"],
    ["?kind=page&installed=1", "/plugins/marketplace?kind=page&installed=1"],
    ["?q=vn30", "/plugins/marketplace?q=vn30"],
    ["?tab=js&kind=page", "/plugins/marketplace?kind=page"],
    // A word that is no kind, or none.
    ["?kind=nonsense", "/plugins/marketplace"],
    ["?kind=", "/plugins/marketplace"],
  ])("keep /plugins%s on the list or send it to the marketplace", (search, to) => {
    expect(movedPluginsAddress("/plugins", search)).toBe(to);
  });

  it("write the kinds of the list, and read them back in the order of the chips", () => {
    const at = pluginsAddress({ filters: { ...NO_FILTERS, kinds: ["page", "dataset"], q: "x", installed: true } });
    expect(at).toBe("/plugins?kind=dataset,page");
    expect(readPluginsAddress(new URLSearchParams("kind=page,dataset&q=x")).filters).toEqual({ ...NO_FILTERS, kinds: ["dataset", "page"] });
  });
});

describe("words", () => {
  it("every text of the plugins page, the panel and the marketplace has a Vietnamese entry", async () => {
    const found = new Set<string>();
    const refreshed = fakeApi();
    refreshed.catalog.mockResolvedValueOnce(listing([YAHOO, { ...DNSE, installed: true, current: "1.2.0" }])).mockResolvedValue(listing([INSTALLED_YAHOO, { ...DNSE, installed: true, current: "1.2.0" }]));
    const failing = fakeApi();
    failing.catalog.mockRejectedValue(new Error("x"));
    const cases: [PluginsApi, string, string?][] = [
      [fakeApi({ catalog: listing([INSTALLED_YAHOO, DNSE]) }), "/plugins?create=1"],
      [fakeApi({ catalog: listing([]) }), "/plugins"],
      ...(["profile", "connector", "dataset", "execution", "execution-profile", "harness", "page", "profile,page"].map((kinds) => [fakeApi({ catalog: listing([]) }), `/plugins?create=1&kind=${kinds}`]) as [PluginsApi, string][]),
      ...(["dataset", "execution", "page"].map((kind) => [fakeApi({ catalog: listing([INSTALLED_YAHOO, { ...EXEC, installed: true, current: "0.1.0" }]) }), `/plugins?kind=${kind}`]) as [PluginsApi, string][]),
      [failing, "/plugins"],
      [failing, "/plugins/marketplace"],
      [refreshed, "/plugins", "Check for updates"],
      [fakeApi({ catalog: listing(many(30)) }), "/plugins/marketplace?sort=installed"],
      [fakeApi({ catalog: listing([{ ...YAHOO, versions: YAHOO.versions.map((row) => ({ ...row, released_at: "2026-12-10T08:00:00Z" })) }]) }), "/plugins/marketplace?sort=newest"],
      [fakeApi(), "/plugins/marketplace?q=nothing&installed=1"],
      [fakeApi({ offers: offers({ local: false }) }), "/plugins/marketplace?source=official"],
    ];
    for (const [api, at, press] of cases) {
      const { unmount } = view(api, at);
      await waitFor(() => expect(screen.queryByRole("status", { name: /^Loading the/ })).toBeNull());
      if (press) {
        fireEvent.click(screen.getByRole("button", { name: press }));
        await screen.findByText(/^Refreshed:/);
      }
      for (const text of missing(textsOf(document.body))) found.add(text);
      unmount();
    }
    // The catalog's own words (titles, summaries) and the commit are data, not words of the page.
    const data = new Set(listing().entries.flatMap((one) => [one.title, one.summary ?? ""]));
    expect([...found].filter((text) => !data.has(text) && !/^(Plugin \d+|[0-9a-f]{7}|\/plugins.*)$/.test(text)).sort()).toEqual([]);
  }, 30_000);
});
