import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import type { CatalogItem, ChangePrepared, JsPluginItem, PluginsApi } from "../../api/plugins";
import { LanguageProvider } from "../../i18n";
import { readPluginsAddress } from "./address";
import { cliLine, type InstalledRow } from "./model";
import { Detail } from "./Detail";
import { Plugins } from "./Plugins";
import { DNSE, EXEC, fakeApi, item, listing, offers, prepared, TIGHT, VN30, YAHOO } from "./testing";

// FINAL-7402: the Plugins page lists every installed plugin, the review warns only of what is new, and a withdrawn version
// is marked before a person presses Install.

afterEach(cleanup);

const CLICK = { changes: "click" as const, reason: null, message: null };
const PAIRED = offers({ kinds: { js: CLICK, python: CLICK, profile: CLICK, dataset: CLICK }, ui_session: { paired: true, expires_at: "2099-01-01T00:15:00Z", can_pair: true } });

const held = (one: CatalogItem, over: Partial<CatalogItem> = {}): CatalogItem => ({ ...one, installed: true, current: one.latest, ...over });
/** The row `vth plugins list` has for an installed catalog item that is no page. */
const rowOf = (one: CatalogItem): InstalledRow => ({ name: one.id, installed: true, kind: one.plugin_kind, version: one.current });
const page = (id: string, over: Partial<JsPluginItem> = {}): JsPluginItem => ({
  id, name: id.split("/")[1]!, title: `Page ${id}`, version: "1.0.0", commit: null, entry: "index.html", icon: "chart", host_api: 1, permissions: [], connect: [], sends: "", status: "ok", error: null, ...over,
});

function Page({ api, installed }: { api: PluginsApi; installed: () => Promise<InstalledRow[]> }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const now = () => "2026-12-30T09:00:00Z";
  return (
    <>
      <Plugins
        api={api}
        now={now}
        copy={() => undefined}
        installed={installed}
        address={address}
        navigate={go}
        list={{ onDetail: (one) => go(`/plugins?item=${one.id}`) }}
        detail={
          address.item === null
            ? undefined
            : (context) => (
                <Detail
                  context={context} api={api} id={address.item!} version={address.version} now={now} onBack={() => undefined} onVersion={() => undefined}
                  market={address.page === "market" ? { address, navigate: go, onToggleYanked: () => undefined, onOpen: () => undefined } : undefined}
                />
              )
        }
      />
      <p data-testid="where">{`${location.pathname}${location.search}`}</p>
    </>
  );
}

function view(api: PluginsApi, at = "/plugins", rows: InstalledRow[] = [], lang: "en" | "vi" = "en") {
  render(
    <LanguageProvider initial={lang}>
      <MemoryRouter initialEntries={[at]}>
        <Page api={api} installed={async () => rows} />
      </MemoryRouter>
    </LanguageProvider>,
  );
}

const where = () => screen.getByTestId("where").textContent;
const table = () => screen.findByRole("table", { name: "Plugins" });
const line = async (title: string) => (await within(await table()).findAllByText(title))[0]!.closest("tr") as HTMLElement;

// ---- the list ----

const connector = (at: number) => item({ id: `equitysi.venue-${at}`, name: `equitysi.venue-${at}`, kind: "connector", title: `Venue ${at}`, latest: "0.2.0", versions: [{ ...EXEC.versions[0]!, version: "0.1.0" }, { ...EXEC.versions[0]!, version: "0.2.0" }] });
const CONNECTORS = [1, 2, 3, 4, 5].map((at) => held(connector(at), at === 1 ? { current: "0.1.0", update_available: true } : {}));
const SOURCE = held(item({ id: "kimnt93.feed", name: "kimnt93.feed", kind: "source", title: "Feed source", owner: "kimnt93", tier: "community" }));
const PACKAGES = [...CONNECTORS, SOURCE, held(EXEC)];
const COPIES = [held(TIGHT), held(VN30)];
/** Installed by address: the catalog has none of them. */
const ELSEWHERE: InstalledRow[] = [
  { name: "someone.lab", owner: "someone", slug: "lab", kind: "execution", group: "vector_trading.execution", installed: true, version: "0.3.0" },
  { name: "someone/night", owner: "someone", slug: "night", kind: "profile", installed: true, version: "2.0.0" },
  { name: "someone/ticks", owner: "someone", slug: "ticks", kind: "dataset", installed: true, version: "1.4.0" },
];
/** 14 plugins, of all five kinds; the page and one row of a package are there twice, and one row is not installed. */
const FOURTEEN = {
  catalog: listing([held(YAHOO), DNSE, ...PACKAGES, ...COPIES, connector(9)]),
  pages: [page(YAHOO.id, { title: YAHOO.title, version: "1.1.0" }), page("someone/board")],
  rows: [...PACKAGES.map(rowOf), rowOf(PACKAGES[0]!), ...COPIES.map(rowOf), ...ELSEWHERE, { name: "vector-trading-exec", installed: false }],
};

describe("the Plugins page", () => {
  const open = (lang: "en" | "vi" = "en") => {
    const api = fakeApi({ catalog: FOURTEEN.catalog, offers: PAIRED });
    api.installedJs.mockResolvedValue(FOURTEEN.pages);
    view(api, "/plugins", FOURTEEN.rows, lang);
    return api;
  };

  it("lists 14 of 14 installed plugins, of all five kinds, each once", async () => {
    open();
    expect(await screen.findByText("14 installed")).toBeInTheDocument();
    const rows = within(await table()).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(14);
    const kinds = rows.map((row) => row.querySelector("[data-kind]")?.getAttribute("data-kind"));
    // In the order of the kind chips.
    expect(kinds).toEqual([...Array(2).fill("profile"), ...Array(5).fill("connector"), ...Array(3).fill("dataset"), ...Array(2).fill("execution"), ...Array(2).fill("page")]);
    expect(screen.queryByText("DNSE data")).toBeNull();
    expect(screen.queryByText("Venue 9")).toBeNull();
    expect(screen.queryByText("Not installed")).toBeNull();
  });

  it("has the versions, the state and the actions of each kind", async () => {
    open();
    const behind = await line("Venue 1");
    expect(behind).toHaveTextContent("0.1.0");
    expect(behind).toHaveTextContent("Update available (to 0.2.0)");
    fireEvent.click(within(behind).getByRole("button", { name: /^More for/ }));
    expect(screen.getAllByRole("menuitem").map((one) => one.textContent)).toEqual([expect.stringContaining("Pin"), expect.stringContaining("Remove")]);
    fireEvent.click(within(behind).getByRole("button", { name: "Update to 0.2.0 venue-1" }));
    expect(where()).toBe("/plugins?change=update:equitysi.venue-1@0.2.0");
  });

  it("says of a plugin that the catalog does not list that it changes on a terminal, and never that it is up to date", async () => {
    open();
    const lab = await line("lab");
    expect(lab).toHaveTextContent("someone/lab");
    expect(lab).toHaveTextContent("0.3.0");
    expect(lab).toHaveTextContent("The catalog does not list it, so it changes only on a terminal.");
    expect(within(lab).queryByText("Up to date")).toBeNull();
    expect(within(lab).queryByRole("button")).toBeNull();
    const board = await line("Page someone/board");
    fireEvent.click(within(board).getByRole("button", { name: /^More for/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Open/ }));
    expect(where()).toBe("/plugins/someone/board");
  });

  it("says that a package does not load, with why", async () => {
    const api = fakeApi({ catalog: listing([held(EXEC)]), offers: PAIRED });
    view(api, "/plugins", [{ ...rowOf(held(EXEC)), status: "broken", error: "no module named exec" }]);
    const row = await line("Execution algorithms");
    expect(row).toHaveTextContent("Does not load");
    expect(row).toHaveTextContent("no module named exec");
  });

  it("points to the Marketplace when it is empty", async () => {
    view(fakeApi(), "/plugins?show=yanked");
    expect(await screen.findByText("Plugins that are not installed are in the Marketplace.")).toBeInTheDocument();
    expect(screen.queryByText("Yahoo chart")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open the Marketplace" }));
    expect(where()).toBe("/plugins/marketplace");
  });

  it("says when a part of the list could not be read, and gives no number", async () => {
    const api = fakeApi({ catalog: listing([held(YAHOO)]) });
    api.installedJs.mockRejectedValue(new Error("no answer"));
    view(api);
    expect(await line("Yahoo chart")).toBeInTheDocument();
    expect(await screen.findByText("Some installed plugins could not be read")).toBeInTheDocument();
    expect(screen.queryByText(/^\d+ installed$/)).toBeNull();
  });
});

// ---- the review ----

describe("the review of an update", () => {
  const PACK = held(connector(1), { current: "0.1.0", update_available: true });
  const HOSTS = { kind: "connector", hosts: ["api.venue.example"], sends: "Orders.", credentials: ["VENUE_KEY"] };
  const review = async (over: Partial<ChangePrepared["review"]>, change = "update:equitysi.venue-1@0.2.0") => {
    const api = fakeApi({ catalog: listing([PACK]), offers: PAIRED, review: (request) => prepared(request, { kind: "connector", from_version: "0.1.0", manifest: HOSTS as never, ...over }) });
    view(api, `/plugins?change=${change}`, [rowOf(PACK)]);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("Connects to");
    return dialog;
  };
  const NOTHING = { permissions: [], hosts: [], credentials: [] };

  it("has no box when the new version names the same host", async () => {
    const dialog = await review({ widened: NOTHING, compared: true });
    expect(within(dialog).getByText("api.venue.example")).toBeInTheDocument();
    expect(within(dialog).queryByText(/Widened/)).toBeNull();
    expect(within(dialog).queryByRole("checkbox")).toBeNull();
    expect(within(dialog).getByRole("button", { name: /^Update venue-1 to 0\.2\.0/ })).toBeEnabled();
  });

  it("names a new host and a new credential, and needs their tick", async () => {
    const dialog = await review({ widened: { ...NOTHING, hosts: ["b.example"], credentials: ["SECOND_KEY"] }, compared: true });
    const box = within(dialog).getByText("Widened: this update asks for more").parentElement!.parentElement!;
    expect(box).toHaveTextContent("0.2.0 adds 1 host and 1 credential that 0.1.0 does not have.");
    expect(box).toHaveTextContent("SECOND_KEY");
    expect(box).not.toHaveTextContent("VENUE_KEY");
    const main = within(dialog).getByRole("button", { name: /^Update venue-1/ });
    expect(main).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "I accept the added permissions, hosts and credentials" }));
    expect(main).toBeEnabled();
  });

  it("says that vth cannot compare, lists all, calls none of it new and still needs a tick", async () => {
    const dialog = await review({ widened: { ...NOTHING, hosts: HOSTS.hosts, credentials: HOSTS.credentials }, compared: false });
    const box = within(dialog).getByText("vth cannot compare with the installed version").parentElement!.parentElement!;
    expect(box).toHaveTextContent("api.venue.example");
    expect(box).toHaveTextContent("VENUE_KEY");
    expect(box.textContent).not.toMatch(/Widened|\badds?\b|added|\bnew\b/);
    const main = within(dialog).getByRole("button", { name: /^Update venue-1/ });
    expect(main).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "I accept all that this version asks for" }));
    expect(main).toBeEnabled();
  });

  it("is titled Roll back when it goes to an older version, installed or used", async () => {
    const back = await review({ from_version: "0.2.0", to_version: "0.1.0", widened: NOTHING, compared: true }, "install:equitysi.venue-1@0.1.0");
    expect(within(back).getByRole("heading", { level: 2 })).toHaveTextContent("Roll back venue-1 0.2.0 to 0.1.0");
    expect(within(back).getByRole("button", { name: /^Roll back venue-1 to 0\.1\.0/ })).toBeInTheDocument();
    cleanup();
    const used = await review({ from_version: "0.2.0", to_version: "0.1.0", widened: NOTHING }, "use:equitysi.venue-1@0.1.0");
    expect(within(used).getByRole("heading", { level: 2 })).toHaveTextContent(/^Roll back/);
  });
});

describe("what a plugin reaches", () => {
  const STATEMENT = "The list is the author's statement; vth does not enforce it.";
  const NONE = { hosts: [], permissions: [], credentials: [], sends: "" };
  const reach = async (one: CatalogItem, kind: string, hosts: string[]) => {
    const api = fakeApi({ catalog: listing([one]), offers: PAIRED, review: (request) => prepared(request, { kind, manifest: { ...NONE, hosts } as never }) });
    api.entry.mockImplementation(async (id: string) => ({ id, kind: "js" as const, title: "x", description: null, changelog: null, cover: null, screenshots: [], needs: { ...NONE, hosts } }));
    view(api, `/plugins?change=install:${one.id}@${one.latest}`);
    const inReview = (await within(await screen.findByRole("dialog")).findByText("Connects to")).parentElement!.textContent;
    cleanup();
    view(api, `/plugins?item=${one.id}`);
    await screen.findByText("What it sends");
    const onPage = screen.getByText("Connects to").parentElement!.textContent;
    return [inReview, onPage].map((text) => text?.replace(/^Connects to/, ""));
  };

  it.each([
    ["a page", YAHOO, "js", "Nothing: it cannot reach the internet."],
    ["a package", EXEC, "execution", `It names no host. ${STATEMENT}`],
    ["a profile", TIGHT, "profile", "Nothing: it is a file of settings."],
  ])("says of %s without a host only what holds for its kind, in the review and on its page", async (_what, one, kind, text) => {
    expect(await reach(one, kind, [])).toEqual([text, text]);
  });

  it("says under the hosts of a package that the list is the author's statement, and not under those of a page", async () => {
    for (const text of await reach(EXEC, "execution", ["api.venue.example"])) {
      expect(text).toContain("api.venue.example");
      expect(text).toContain(STATEMENT);
    }
    for (const text of await reach(YAHOO, "js", ["https://a.example"])) {
      expect(text).toContain("a.example");
      expect(text).not.toContain(STATEMENT);
    }
  });
});

// ---- a withdrawn plugin ----

describe("a plugin whose only version is withdrawn", () => {
  const GONE = item({ id: "kimnt93/dnse-account", name: "dnse-account", owner: "kimnt93", tier: "community", title: "DNSE account", latest: "1.0.0", versions: [{ ...YAHOO.versions[0]!, yanked: true }] });

  it("prints the command that the terminal accepts", () => {
    expect(cliLine(GONE, "1.0.0")).toBe("vth plugins install kimnt93/dnse-account --version 1.0.0 --allow-yanked");
    expect(cliLine(DNSE, "1.2.0")).toBe("vth plugins install kimnt93/dnse-data --version 1.2.0");
  });

  it("is marked on its card, whose button says what it installs", async () => {
    view(fakeApi({ catalog: listing([GONE, YAHOO]) }), "/plugins/marketplace");
    const card = (await screen.findByText("DNSE account")).closest("article") as HTMLElement;
    expect(within(card).getByText("Withdrawn")).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Install a withdrawn version kimnt93/dnse-account" }));
    expect(where()).toContain("change=install:kimnt93/dnse-account@1.0.0");
    expect(within((await screen.findByText("Yahoo chart")).closest("article") as HTMLElement).queryByText("Withdrawn")).toBeNull();
  });

  it("is marked on its page, which shows the version without a click on Show yanked", async () => {
    const api = fakeApi({ catalog: listing([GONE]) });
    view(api, `/plugins/marketplace?item=${GONE.id}`);
    const versions = await screen.findByRole("table", { name: "Versions of kimnt93/dnse-account" });
    expect(within(versions).getByText("1.0.0")).toBeInTheDocument();
    expect(screen.getAllByText("Withdrawn").length).toBeGreaterThan(1);
    expect(screen.getByRole("button", { name: "Install a withdrawn version kimnt93/dnse-account" })).toBeInTheDocument();
    expect(screen.getByText(cliLine(GONE, "1.0.0"))).toBeInTheDocument();
    cleanup();
    view(api, `/plugins?item=${GONE.id}`);
    expect(await screen.findByRole("button", { name: "Install a withdrawn version kimnt93/dnse-account" })).toBeInTheDocument();
  });

  it("is marked in the row of the list too", async () => {
    view(fakeApi({ catalog: listing([held(GONE)]) }));
    const row = await line("DNSE account");
    expect(within(row).getByText("Withdrawn")).toBeInTheDocument();
    expect(within(row).queryByText("Yanked")).toBeNull();
  });
});

describe("the Vietnamese pages", () => {
  it("translate the mark of an update and the search field whole", async () => {
    view(fakeApi({ catalog: listing([held(YAHOO, { current: "1.0.0", update_available: true })]) }), "/plugins/marketplace", [], "vi");
    expect(await screen.findByText("Có bản cập nhật")).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toHaveAttribute("placeholder", "Tìm theo id, tên hoặc chủ sở hữu");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "yahoo" } });
    expect(await screen.findByRole("button", { name: "Xóa tìm trong chợ plugin" })).toBeInTheDocument();
  });
});
