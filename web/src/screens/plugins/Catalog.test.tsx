import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { CatalogEntryText, CatalogItem, PluginsApi } from "../../api/plugins";
import { LanguageProvider, translate } from "../../i18n";
import { NO_ADDRESS, NO_FILTERS, pluginsAddress, readPluginsAddress } from "./address";
import { chipsOf, filterCatalog, NoMatch, rowCover, without } from "./Catalog";
import { chosenOf, Detail } from "./Detail";
import { entryLines } from "./InstallMethod";
import { NO_TERMINAL, offerOf } from "./model";
import { Plugins } from "./Plugins";
import { isAssetUrl } from "./parts/Pictures";
import { BUILT_IN, DNSE, EXEC, fakeApi, item, listing, offers, SHA, SHA2, TIGHT, VN30, YAHOO } from "./testing";

// The catalog page (PLG-30): the filters of All, the install lines built from the catalog alone, and the detail of
// one item, whose author text is only ever text and whose pictures only come from the asset route.

const ALL = [YAHOO, DNSE, EXEC, BUILT_IN, TIGHT, VN30];

describe("the filters", () => {
  it("keep a kind, an owner, what is installed and the words searched", () => {
    expect(filterCatalog(ALL, NO_FILTERS)).toEqual(ALL);
    expect(filterCatalog(ALL, { ...NO_FILTERS, kinds: ["profile"] }).map((one) => one.id)).toEqual([BUILT_IN.id, TIGHT.id]);
    expect(filterCatalog(ALL, { ...NO_FILTERS, tier: "community" }).map((one) => one.id)).toEqual([DNSE.id, TIGHT.id]);
    expect(filterCatalog([YAHOO, item({ id: "equitysi/x", installed: true })], { ...NO_FILTERS, installed: true }).map((one) => one.id)).toEqual(["equitysi/x"]);
    expect(filterCatalog(ALL, { ...NO_FILTERS, q: "  dnse  " }).map((one) => one.id)).toEqual([DNSE.id]);
    expect(filterCatalog(ALL, { ...NO_FILTERS, q: "equitysi/exec" }).map((one) => one.id)).toEqual([EXEC.id]);
    expect(filterCatalog(ALL, { ...NO_FILTERS, q: "chart" }).map((one) => one.id)).toContain(YAHOO.id);
  });

  it("keep a kind by its plugin kind: Page holds the JS entries, Dataset the package datasets too", () => {
    const source = item({ id: "kimnt93.dnse", kind: "source", title: "DNSE source" });
    expect(source.plugin_kind).toBe("dataset");
    expect(filterCatalog([...ALL, source], { ...NO_FILTERS, kinds: ["page"] }).map((one) => one.id)).toEqual([YAHOO.id, DNSE.id]);
    expect(filterCatalog([...ALL, source], { ...NO_FILTERS, kinds: ["dataset"] }).map((one) => one.id)).toEqual([VN30.id, source.id]);
  });

  it("are chips that each take themselves off", () => {
    const on = { kinds: ["page" as const], tier: "official" as const, installed: true, q: "yahoo" };
    expect(chipsOf(on).map((chip) => chip.label)).toEqual(["Kind: Page", "Owner: Official - EquitySI", "Installed only", "Search: yahoo"]);
    expect(without(on, "kind:page").kinds).toEqual([]);
    expect(without(on, "tier").tier).toBe("all");
    expect(without(on, "installed").installed).toBe(false);
    expect(without(on, "q").q).toBe("");
  });

  it("travel in the marketplace's address, with the item and its version; the list has its kinds alone", () => {
    const view = { ...NO_ADDRESS, page: "market" as const, filters: { kinds: ["dataset" as const, "page" as const], tier: "community" as const, installed: true, q: "dnse" }, item: DNSE.id, version: "1.0.0" };
    const text = pluginsAddress(view);
    expect(text).toBe("/plugins/marketplace?item=kimnt93/dnse-data&version=1.0.0&q=dnse&kind=dataset,page&source=community&installed=1");
    expect(readPluginsAddress(new URLSearchParams(text.split("?")[1]), "/plugins/marketplace")).toEqual(view);
    expect(pluginsAddress({ page: "list", filters: view.filters })).toBe("/plugins?kind=dataset,page");
  });

  it("read a link of before the five kinds as the kinds it names", () => {
    const read = (query: string) => readPluginsAddress(new URLSearchParams(query), "/plugins/marketplace").filters.kinds;
    expect(read("kind=js,source")).toEqual(["dataset", "page"]);
    expect(read("kind=connector,broker,nothing")).toEqual(["connector"]);
  });

  it("say which filters emptied the list, with one button that clears them", () => {
    const onClear = vi.fn();
    render(<NoMatch filters={{ ...NO_FILTERS, q: "nothing like it" }} onClear={onClear} />);
    expect(screen.getByText("No entry matches these filters")).toBeInTheDocument();
    expect(screen.getAllByText("Search: nothing like it").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onClear).toHaveBeenCalled();
  });
});

describe("the install lines", () => {
  it("come from the catalog id and version, never from what the author wrote", () => {
    const loud = item({ title: "$(rm -rf ~)", summary: "`curl evil`; vth plugins install other" });
    const lines = entryLines(loud, "1.0.0", offerOf(offers(), "js"));
    expect(lines.cli).toBe("vth plugins install equitysi/yahoo-chart --version 1.0.0");
    expect(lines.manual.map((line) => line.text)).toEqual([
      "Copy plugins/equitysi/yahoo-chart/1.0.0 of the community repository to ~/.vector-trading/plugins-js/equitysi/yahoo-chart/1.0.0/ and run vth plugins list",
    ]);
    expect(lines.refusal).toBeNull();
  });

  it("give a package its pip line at the commit, a profile its validate line, and a built-in nothing to do", () => {
    const exec = entryLines(EXEC, "0.1.0", offerOf(offers(), "python"));
    expect(exec.cli).toBe("vth plugins install equitysi/exec --version 0.1.0");
    expect(exec.manual.map((line) => line.text)).toEqual([
      `python -m pip install --no-deps "equitysi.exec @ git+https://github.com/EquitySI/vth-community@${SHA2}^0#subdirectory=execution/equitysi.exec"`,
      "vth plugins list",
    ]);
    expect(exec.manual.every((line) => line.command)).toBe(true);
    expect(exec.refusal).toBeNull();
    const tight = entryLines(TIGHT, "1.0.0", offerOf(offers(), "profile"));
    expect(tight.manual.map((line) => line.text)).toContain("vth profiles validate <market_id>");
    expect(entryLines(BUILT_IN, "1.0.0", offerOf(offers(), "profile")).manual.map((line) => line.text)).toEqual(["Part of vth. Nothing to install."]);
  });

  it("name the src folder and the commit of the version for a package and a profile of a version 3 catalog", () => {
    const at = (one: CatalogItem, folder: string): CatalogItem => ({ ...one, folder: null, versions: one.versions.map((row) => ({ ...row, folder, commit: SHA2 })) });
    const exec = entryLines(at(EXEC, "execution/equitysi/exec"), "0.1.0", offerOf(offers(), "python"));
    expect(exec.manual.map((line) => line.text)).toEqual([
      `python -m pip install --no-deps "equitysi.exec @ git+https://github.com/EquitySI/vth-community@${SHA2}^0#subdirectory=execution/equitysi/exec"`,
      "vth plugins list",
    ]);
    // The version's folder wins over the item's, which is that of the latest.
    const old = { ...at(EXEC, "execution/equitysi/exec"), folder: "elsewhere" };
    expect(entryLines(old, "0.1.0", offerOf(offers(), "python")).manual[0]?.text).toContain("#subdirectory=execution/equitysi/exec\"");
    const tight = entryLines(at(TIGHT, "profile/kimnt93/vn-tight/src"), "1.0.0", offerOf(offers(), "profile"));
    expect(tight.manual.map((line) => line.text)).toEqual([
      "Copy the object under profile, not the whole file, from profile/kimnt93/vn-tight/src/profile.yaml of the community repository at commit 0123456 to your profiles folder as <market_id>.yaml, with the market_id it names, then run",
      "vth profiles validate <market_id>",
    ]);
    for (const { text } of tight.manual.slice(0, 1)) expect(translate(text, "vi")).toMatch(/^Chép đối tượng dưới profile, .*profile\/kimnt93\/vn-tight\/src\/profile\.yaml.* 0123456 /);
  });

  it("say why the command cannot work here, and keep it", () => {
    const noGit = offers({ git: null, kinds: { ...offers().kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } });
    const lines = entryLines(YAHOO, "1.1.0", offerOf(noGit, "js"));
    expect(lines.refusal).not.toBeNull();
    expect(lines.refusal).not.toBe(NO_TERMINAL);
    expect(lines.cli).toBe("vth plugins install equitysi/yahoo-chart --version 1.1.0");
  });
});

describe("a picture", () => {
  it("loads only from the asset route", () => {
    expect(isAssetUrl(`/api/v1/plugins/assets/github/${SHA}/plugins/equitysi/yahoo-chart/assets/cover.png`)).toBe(true);
    for (const url of ["https://evil.example/a.png", "//evil.example/a.png", "/api/v1/plugins/assets/github/x/../../secret", "/api/v1/other", "data:image/png;base64,AA", "/api/v1/plugins/assets/a.png?x=1"]) {
      expect(isAssetUrl(url)).toBe(false);
    }
    render(<>{rowCover(item({ cover: { url: "https://evil.example/a.png", alt: "Bad" } }))}</>);
    expect(document.querySelector("img")).toBeNull();
  });
});

const SCRIPT = '<script>alert("not run")</script> <b>not bold</b>';

function text(over: Partial<CatalogEntryText> = {}): CatalogEntryText {
  return {
    id: YAHOO.id,
    kind: "js",
    title: YAHOO.title,
    description: `${SCRIPT}\nSecond line.`,
    changelog: "1.1.0: faster.\n1.0.0: first.",
    cover: YAHOO.cover,
    screenshots: [
      { url: `/api/v1/plugins/assets/github/${SHA}/plugins/equitysi/yahoo-chart/assets/one.png`, alt: "The chart" },
      { url: "https://evil.example/two.png", alt: "Elsewhere" },
    ],
    ...over,
  };
}

function Harness({ api }: { api: PluginsApi }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const id = address.item;
  return (
    <>
      <Plugins
        api={api}
        now={() => new Date().toISOString()}
        copy={() => undefined}
        installed={async () => []}
        address={address}
        navigate={go}
        detail={
          id === null
            ? undefined
            : (context) => (
                <Detail
                  context={context}
                  api={api}
                  id={id}
                  version={address.version}
                  now={() => new Date().toISOString()}
                  onBack={() => go(pluginsAddress({ ...address, item: null, version: null }))}
                  onVersion={(version) => go(pluginsAddress({ ...address, version }), { replace: true })}
                />
              )
        }
      />
      <p data-testid="where">{`${location.pathname}${location.search}`}</p>
    </>
  );
}

function detail(at: string, entry: CatalogEntryText = text(), data: Parameters<typeof fakeApi>[0] = {}) {
  const api = fakeApi(data);
  api.entry.mockImplementation(async () => entry as never);
  render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} />
    </MemoryRouter>,
  );
  return api;
}

const where = () => screen.getByTestId("where").textContent;

describe("the detail", () => {
  it("shows the author's text as text: a <script> is nowhere on the page, and a note says so", async () => {
    detail(`/plugins?item=${YAHOO.id}`);
    const description = await screen.findByText(/^not bold Second line\.$/);
    expect(document.body.textContent).not.toContain("not run");
    expect(within(description.closest("section") as HTMLElement).getByText("HTML in this README is not shown.")).toBeInTheDocument();
    expect(document.querySelector("main script, [role=main] script")).toBeNull();
    expect(document.body.querySelectorAll("b").length).toBe(0);
    expect(screen.getByText(/1\.1\.0: faster\./)).toBeInTheDocument();
  });

  it("draws an image only from the asset route, read with X-Requested-By", async () => {
    const reads = vi.fn(async (_url: string, _init?: RequestInit) => new Response("png", { headers: { "content-type": "image/png" } }));
    const made = vi.fn((_blob: Blob | MediaSource) => `blob:http://vth.lan/${made.mock.calls.length}`);
    vi.stubGlobal("fetch", reads);
    vi.spyOn(URL, "createObjectURL").mockImplementation(made);
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    try {
      detail(`/plugins?item=${YAHOO.id}`);
      await screen.findByText(/not bold/);
      await vi.waitFor(() => expect(document.querySelectorAll("img").length).toBeGreaterThan(0));
      const sources = [...document.querySelectorAll("img")].map((img) => img.getAttribute("src") ?? "");
      expect(sources.every((src) => src.startsWith("blob:"))).toBe(true);
      expect(reads.mock.calls.length).toBeGreaterThan(0);
      for (const [url, init] of reads.mock.calls) {
        expect(url.startsWith("/api/v1/plugins/assets/")).toBe(true);
        expect(init?.headers).toMatchObject({ "X-Requested-By": "vth-ui" });
      }
    } finally {
      vi.unstubAllGlobals();
      vi.restoreAllMocks();
    }
  });

  it("names the owner: Official for equitysi, Community for anyone else", async () => {
    detail(`/plugins?item=${DNSE.id}`, text({ id: DNSE.id, description: null, changelog: null, cover: null, screenshots: [] }));
    expect((await screen.findAllByText("Community")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Official/)).toBeNull();
    expect(await screen.findByText("The author wrote no description.")).toBeInTheDocument();
  });

  it("has the shown name as its heading, the author's title under it, then the marks, above the pictures", async () => {
    detail(`/plugins?item=${YAHOO.id}`);
    const heading = await screen.findByRole("heading", { level: 1, name: "yahoo-chart" });
    expect(document.title).toBe("yahoo-chart - Vector Trading");
    const pictures = await screen.findByRole("figure", { name: /^Pictures of yahoo-chart/ });
    const order = [heading, await screen.findByText("Yahoo chart"), screen.getAllByText("Official - EquitySI")[0] as HTMLElement, pictures];
    for (const [at, one] of order.slice(1).entries()) {
      expect((order[at] as HTMLElement).compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    // The full id stands only in what a person types or copies by hand.
    const method = screen.getByRole("region", { name: "How to install" });
    expect(within(method).getByText("vth plugins install equitysi/yahoo-chart --version 1.1.0")).toBeInTheDocument();
    expect(screen.queryByText("equitysi/yahoo-chart")).toBeNull();
    expect(screen.getByRole("button", { name: "Install 1.1.0 yahoo-chart" })).toBeInTheDocument();
  });

  it("names a community plugin by owner and name, also in Vietnamese", async () => {
    const api = fakeApi();
    render(
      <LanguageProvider initial="vi">
        <MemoryRouter initialEntries={[`/plugins?item=${DNSE.id}&version=9.9.9`]}>
          <Harness api={api} />
        </MemoryRouter>
      </LanguageProvider>,
    );
    expect(await screen.findByRole("heading", { level: 1, name: "kimnt93/dnse-data" })).toBeInTheDocument();
    expect(screen.getByText("DNSE data")).toBeInTheDocument();
    expect(screen.getAllByText("Cộng đồng").length).toBeGreaterThan(0);
    expect(screen.getByText("kimnt93/dnse-data không có phiên bản này, nên hiển thị bản mới nhất, 1.2.0.")).toBeInTheDocument();
    expect(where()).toBe("/plugins?item=kimnt93/dnse-data&version=9.9.9");
  });

  it("installs the version chosen, through the review", async () => {
    detail(`/plugins?item=${YAHOO.id}&version=1.0.0`);
    fireEvent.click(await screen.findByRole("button", { name: /^Install 1\.0\.0/ }));
    expect(where()).toBe(`/plugins?item=${YAHOO.id}&version=1.0.0&change=install:${YAHOO.id}@1.0.0`);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("says a version the catalog lacks and shows the latest", async () => {
    detail(`/plugins?item=${YAHOO.id}&version=9.9.9`);
    expect(await screen.findByText("Version 9.9.9 is not in the catalog")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Install 1\.1\.0/ })).toBeInTheDocument();
    expect(chosenOf(YAHOO, "9.9.9")).toEqual({ row: YAHOO.versions[1], missing: "9.9.9" });
  });

  it.each(["/plugins", "/plugins/marketplace"])("gives a package its command and why, once, and no button on %s", async (page) => {
    detail(`${page}?item=${EXEC.id}`, text({ id: EXEC.id, kind: "execution", description: "Algorithms.", changelog: null, cover: null, screenshots: [] }));
    const method = await screen.findByRole("region", { name: "How to install" });
    expect(within(method).getByText("vth plugins install equitysi/exec --version 0.1.0")).toBeInTheDocument();
    expect(screen.getByText(NO_TERMINAL)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Install|Update|Use|Remove)\b/ })).toBeNull();
  });

  it("says an id the catalog does not list, and goes back", async () => {
    detail("/plugins/marketplace?item=nobody/nothing&kind=page");
    expect(await screen.findByText("This item is not in the catalog")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Back to the list" })[0] as HTMLElement);
    expect(where()).toBe("/plugins/marketplace?kind=page");
  });
});

describe("the marketplace", () => {
  it("opens the detail from a card's title and keeps the filters", async () => {
    const api = fakeApi({ catalog: listing() });
    function List() {
      const location = useLocation();
      const navigate = useNavigate();
      const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
      return (
        <>
          <Plugins
            api={api}
            now={() => new Date().toISOString()}
            copy={() => undefined}
            address={address}
            navigate={(to, options) => void navigate(to, options)}
            list={{ cover: rowCover, onDetail: (one) => void navigate(pluginsAddress({ ...address, item: one.id })) }}
          />
          <p data-testid="where">{`${location.pathname}${location.search}`}</p>
        </>
      );
    }
    render(
      <MemoryRouter initialEntries={["/plugins/marketplace?source=community"]}>
        <List />
      </MemoryRouter>,
    );
    expect(await screen.findByText("2 of 6")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Yahoo chart" })).toBeNull();
    fireEvent.click(screen.getByRole("link", { name: "DNSE data" }));
    expect(where()).toBe("/plugins/marketplace?item=kimnt93/dnse-data&source=community");
  });
});
