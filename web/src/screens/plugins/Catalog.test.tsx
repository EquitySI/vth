import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { CatalogEntryText, PluginsApi } from "../../api/plugins";
import { NO_FILTERS, pluginsAddress, readPluginsAddress } from "./address";
import { catalogFilter, chipsOf, filterCatalog, rowCover, without } from "./Catalog";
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

  it("are chips that each take themselves off", () => {
    const on = { kinds: ["js" as const], tier: "official" as const, installed: true, q: "yahoo" };
    expect(chipsOf(on).map((chip) => chip.label)).toEqual(["Kind: Plugin", "Owner: Official - EquitySI", "Installed only", "Search: yahoo"]);
    expect(without(on, "kind:js").kinds).toEqual([]);
    expect(without(on, "tier").tier).toBe("all");
    expect(without(on, "installed").installed).toBe(false);
    expect(without(on, "q").q).toBe("");
  });

  it("travel in the address, with the item and its version", () => {
    const view = { tab: "all" as const, yanked: false, change: null, filters: { kinds: ["js" as const, "dataset" as const], tier: "community" as const, installed: true, q: "dnse" }, item: DNSE.id, version: "1.0.0" };
    const text = pluginsAddress(view);
    expect(text).toBe("/plugins?item=kimnt93/dnse-data&version=1.0.0&kind=js,dataset&tier=community&installed=1&q=dnse");
    expect(readPluginsAddress(new URLSearchParams(text.split("?")[1]))).toEqual(view);
    expect(pluginsAddress({ tab: "js", filters: view.filters })).toBe("/plugins?tab=js");
  });

  it("say which filters emptied the list, with one button that clears them", () => {
    const onChange = vi.fn();
    const { bar } = catalogFilter({ ...NO_FILTERS, q: "nothing like it" }, onChange)(ALL);
    render(<>{bar}</>);
    expect(screen.getByText("No entry matches these filters")).toBeInTheDocument();
    expect(screen.getAllByText("Search: nothing like it").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onChange).toHaveBeenCalledWith(NO_FILTERS);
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
  const address = readPluginsAddress(new URLSearchParams(location.search));
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const id = address.item;
  return (
    <>
      <Plugins
        api={api}
        now={() => new Date().toISOString()}
        copy={() => undefined}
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
  it("shows the author's text as text: a <script> is letters on the page", async () => {
    detail(`/plugins?item=${YAHOO.id}`);
    const description = await screen.findByText(/<script>alert\("not run"\)<\/script>/);
    expect(description.textContent).toContain("<b>not bold</b>");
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

  it("gives a package its command and why, and no button", async () => {
    detail(`/plugins?item=${EXEC.id}`, text({ id: EXEC.id, kind: "execution", description: "Algorithms.", changelog: null, cover: null, screenshots: [] }));
    const method = await screen.findByRole("region", { name: "How to install" });
    expect(within(method).getByText("vth plugins install equitysi/exec --version 0.1.0")).toBeInTheDocument();
    expect(screen.getByText(NO_TERMINAL)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Install|Update|Use|Remove)\b/ })).toBeNull();
  });

  it("says an id the catalog does not list, and goes back", async () => {
    detail("/plugins?item=nobody/nothing&kind=js");
    expect(await screen.findByText("This item is not in the catalog")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Back to the list" })[0] as HTMLElement);
    expect(where()).toBe("/plugins?kind=js");
  });
});

describe("the list", () => {
  it("opens the detail from a title and keeps the filters", async () => {
    const api = fakeApi({ catalog: listing() });
    function List() {
      const location = useLocation();
      const navigate = useNavigate();
      const address = readPluginsAddress(new URLSearchParams(location.search));
      return (
        <>
          <Plugins
            api={api}
            now={() => new Date().toISOString()}
            copy={() => undefined}
            address={address}
            navigate={(to, options) => void navigate(to, options)}
            filter={catalogFilter(address.filters, (filters) => void navigate(pluginsAddress({ ...address, filters }), { replace: true }))}
            list={{ cover: rowCover, onDetail: (one) => void navigate(pluginsAddress({ ...address, item: one.id })) }}
          />
          <p data-testid="where">{`${location.pathname}${location.search}`}</p>
        </>
      );
    }
    render(
      <MemoryRouter initialEntries={["/plugins?tier=community"]}>
        <List />
      </MemoryRouter>,
    );
    expect(await screen.findByText("2 of 6")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Yahoo chart" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "DNSE data" }));
    expect(where()).toBe("/plugins?item=kimnt93/dnse-data&tier=community");
  });
});
