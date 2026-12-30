import { act, cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { jsPluginAddress, type CatalogItem, type ChangeJobState, type ChangeOffers, type JsPluginItem, type PluginsApi } from "../src/api/plugins";
import { ApiError } from "../src/design/contract/common";
import { pluginsAddress, readPluginsAddress } from "../src/screens/plugins/address";
import { BROKER_NOTE, REMOVES_NOTE, WRITES_NOTE } from "../src/screens/plugins/change";
import { Detail } from "../src/screens/plugins/Detail";
import { NEWS_POLL_MS, RESTART_TEXT } from "../src/screens/plugins/news";
import { Plugins } from "../src/screens/plugins/Plugins";
import { BUILT_IN, DNSE, EXEC, fakeApi, item, listing, offers, prepared, refused, SHA, TIGHT, VN30, YAHOO } from "../src/screens/plugins/testing";
import { missing, textsOf } from "./i18n-words";

// What the accepted design of the plugin pages shows and the web did not (FINAL-25): the list's row, the card, the review
// of each kind, and the detail as the marketplace opens it. Each case fails when its element is taken away.

vi.setConfig({ testTimeout: 30_000 });
configure({ asyncUtilTimeout: 5_000 });

const CLICK = { changes: "click" as const, reason: null, message: null };
const PAIRED: ChangeOffers = offers({ kinds: { js: CLICK, python: CLICK, profile: CLICK, dataset: CLICK }, ui_session: { paired: true, expires_at: "2099-01-01T00:15:00Z", can_pair: true } });
const version = (v: string, over: Partial<CatalogItem["versions"][number]> = {}) => ({ version: v, yanked: false, folder: "f", commit: null, built_in: null, installed: false, ...over });
const HELD = item({ installed: true, current: "1.1.0", versions: [version("1.0.0", { installed: true }), version("1.1.0", { installed: true })] });
const BROKEN: JsPluginItem = {
  id: YAHOO.id, name: "yahoo-chart", title: "Yahoo chart", version: "1.1.0", commit: null, entry: "index.html", icon: "chart", host_api: 1,
  permissions: [], connect: [], sends: "", status: "broken", error: "vth-plugin.json is missing",
};

function Page({ api }: { api: PluginsApi }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const [now] = useState(() => () => new Date().toISOString());
  return (
    <>
      <Plugins
        key={address.page}
        api={api}
        now={now}
        copy={() => undefined}
        installed={async () => [{ id: "kimnt93.other", kind: "profile" }] as never}
        address={address}
        navigate={go}
        list={{ onDetail: (one) => go(pluginsAddress({ ...address, change: null, item: one.id, version: null })) }}
        detail={
          address.item === null
            ? undefined
            : (context) => (
                <Detail
                  context={context}
                  api={api}
                  id={address.item!}
                  version={address.version}
                  now={now}
                  onBack={() => go(pluginsAddress({ ...address, item: null, version: null, change: null }))}
                  onVersion={() => undefined}
                  market={
                    address.page === "market"
                      ? {
                          address,
                          navigate: go,
                          onToggleYanked: () => go(pluginsAddress({ ...address, yanked: !address.yanked }), { replace: true }),
                          onOpen: (one) => go(jsPluginAddress(one.id)),
                        }
                      : undefined
                  }
                />
              )
        }
      />
      <p data-testid="where">{`${location.pathname}${location.search}`}</p>
    </>
  );
}

const view = (api: PluginsApi, at = "/plugins") =>
  render(
    <MemoryRouter initialEntries={[at]}>
      <Page api={api} />
    </MemoryRouter>,
  );
const where = () => screen.getByTestId("where").textContent;
const rowOf = async (title: string) => (await screen.findByText(title)).closest("tr") as HTMLElement;
/** The card (a heading over its body) that has this title. */
const boxOf = async (title: string) => (await screen.findByRole("heading", { name: title })).parentElement!.parentElement as HTMLElement;
const cardOf = async (title: string) => (await screen.findByText(title)).closest("article") as HTMLElement;

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("png", { headers: { "content-type": "image/png" } })));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the list", () => {
  it("opens the detail on a press on the row, and not on a press on one of its buttons", async () => {
    view(fakeApi({ catalog: listing([HELD, DNSE]) }));
    const row = await rowOf("Yahoo chart");
    fireEvent.click(within(row).getByRole("button", { name: "More for yahoo-chart" }));
    expect(where()).toBe("/plugins");
    fireEvent.click(within(row).getByText("Up to date"));
    expect(where()).toBe("/plugins?item=equitysi/yahoo-chart");
  });

  it("gives its columns the design's shares of the width", async () => {
    view(fakeApi({ catalog: listing([HELD, DNSE]) }));
    await rowOf("Yahoo chart");
    const widths = [...document.querySelectorAll<HTMLElement>("thead th")].map((col) => col.style.width);
    expect(widths.slice(-4)).toEqual(["9%", "10%", "18%", "24%"]);
  });

  it("offers Open in the menu only for a page that loads", async () => {
    view(fakeApi({ catalog: listing([HELD]) }));
    fireEvent.click(within(await rowOf("Yahoo chart")).getByRole("button", { name: "More for yahoo-chart" }));
    expect(screen.getByRole("menuitem", { name: /^Open/ })).toBeInTheDocument();
    cleanup();
    const api = fakeApi({ catalog: listing([HELD]) });
    api.installedJs.mockResolvedValue([BROKEN]);
    view(api);
    await screen.findByText("Does not load");
    fireEvent.click(within(await rowOf("Yahoo chart")).getByRole("button", { name: "More for yahoo-chart" }));
    expect(screen.getByRole("menuitem", { name: /^Remove/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /^Open/ })).toBeNull();
  });

  it("keeps Open and no change where the page may change nothing", async () => {
    view(fakeApi({ catalog: listing([HELD]), offers: offers({ local: false }) }));
    const row = await rowOf("Yahoo chart");
    fireEvent.click(await within(row).findByRole("button", { name: "More for yahoo-chart" }));
    expect(screen.getAllByRole("menuitem")).toHaveLength(1);
    fireEvent.click(screen.getByRole("menuitem", { name: /^Open/ }));
    expect(where()).toBe("/plugins/equitysi/yahoo-chart");
  });

  it("strikes a withdrawn version in the version menu", async () => {
    view(fakeApi({ catalog: listing([{ ...DNSE, installed: true, current: "1.2.0" }]) }), "/plugins?show=yanked");
    fireEvent.click(await screen.findByRole("button", { name: "Version of kimnt93/dnse-data" }));
    const old = screen.getByRole("menuitem", { name: /^1\.0\.0/ });
    expect(old.querySelector("[data-struck]")).toHaveTextContent("1.0.0");
    expect(screen.getByRole("menuitemcheckbox", { name: /^1\.2\.0/ }).querySelector("[data-struck]")).toBeNull();
  });

  it("names the repository in its line", async () => {
    view(fakeApi(), "/plugins?show=yanked");
    const line = (await screen.findByText("Plugins come from the default repository")).parentElement as HTMLElement;
    expect(line).toHaveTextContent("https://github.com/EquitySI/vth-community");
    expect(line).toHaveTextContent("and a click changes one after you review it.");
  });
});

describe("a card of the marketplace", () => {
  it("says what it adds, for a page, a dataset and a profile, and nothing for a package", async () => {
    view(fakeApi(), "/plugins/marketplace");
    expect(await cardOf("Yahoo chart")).toHaveTextContent("Adds its own tab to the left bar");
    expect(await cardOf("VN30 daily")).toHaveTextContent("Adds an item to Datasets");
    expect(await cardOf("VN tight")).toHaveTextContent("Adds an item to Profiles");
    expect(await cardOf("Execution algorithms")).not.toHaveTextContent(/Adds /);
  });

  it("says that an installed page does not load", async () => {
    const api = fakeApi({ catalog: listing([HELD, DNSE]) });
    api.installedJs.mockResolvedValue([BROKEN]);
    view(api, "/plugins/marketplace");
    expect(within(await cardOf("Yahoo chart")).getByText("Does not load")).toBeInTheDocument();
    expect(within(await cardOf("DNSE data")).queryByText("Does not load")).toBeNull();
  });

  it("is marked when a new version came out while the page was open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi({ catalog: listing([HELD, DNSE]) });
    view(api, "/plugins/marketplace");
    expect((await cardOf("Yahoo chart")).dataset.fresh).toBeUndefined();
    api.catalog.mockResolvedValue(listing([{ ...HELD, latest: "1.2.0" }, DNSE]));
    await act(() => vi.advanceTimersByTimeAsync(NEWS_POLL_MS));
    await screen.findByText("A new version came out");
    expect((await cardOf("Yahoo chart")).dataset.fresh).toBe("true");
    expect((await cardOf("DNSE data")).dataset.fresh).toBeUndefined();
  });
});

describe("the review of a change", () => {
  const review = async (api: PluginsApi, change: string, page = "/plugins/marketplace") => {
    view(api, `${page}?change=${change}`);
    return screen.findByRole("dialog");
  };

  it("says what an install adds, and nothing of it on a removal", async () => {
    const api = () => fakeApi({ offers: PAIRED, catalog: listing([HELD, { ...VN30, adds: "vn30_1d" }]), review: (request) => prepared(request, { kind: request.kind === "js" ? "js" : "dataset" }) });
    expect(await within(await review(api(), "install:equitysi/yahoo-chart@1.1.0")).findByText("Its own tab in the left bar")).toBeInTheDocument();
    cleanup();
    expect(await within(await review(api(), "install:equitysi/vn30-1d@1.0.0")).findByText("An item in Datasets: vn30_1d")).toBeInTheDocument();
    cleanup();
    const removal = await review(api(), "remove:equitysi/yahoo-chart");
    expect(await within(removal).findByText("What stops working")).toBeInTheDocument();
    expect(within(removal).queryByText("Its own tab in the left bar")).toBeNull();
  });

  it("says that an account is read only, for a page that reads one and for no other", async () => {
    const manifest = { permissions: ["broker.read"], connect: [], sends: "Nothing.", host_api: 3 };
    const dialog = await review(fakeApi({ review: (request) => prepared(request, { manifest }) }), "install:equitysi/yahoo-chart@1.1.0");
    expect(await within(dialog).findByText(BROKER_NOTE)).toBeInTheDocument();
    cleanup();
    const plain = await review(fakeApi(), "install:equitysi/yahoo-chart@1.1.0");
    await within(plain).findByText("The symbols you chart, to the stream.");
    expect(within(plain).queryByText(BROKER_NOTE)).toBeNull();
  });

  it("says what a package sends and which credentials it reads, in words when there is none", async () => {
    const pack = (manifest: object) => fakeApi({ offers: PAIRED, review: (request) => prepared(request, { kind: "execution", runs_code: true, manifest: manifest as never }) });
    const quiet = await review(pack({ kind: "execution", hosts: [], sends: "", credentials: [] }), "install:equitysi.exec@0.1.0");
    expect(await within(quiet).findByText("The package did not say what it sends, or to whom.")).toBeInTheDocument();
    expect(within(quiet).getByText("Credentials it can read").parentElement).toHaveTextContent("None.");
    cleanup();
    const open = await review(pack({ kind: "execution", hosts: [], sends: "Child orders, to the venue.", credentials: ["VENUE_KEY"] }), "install:equitysi.exec@0.1.0");
    expect(await within(open).findByText("Child orders, to the venue.")).toBeInTheDocument();
    expect(within(open).getByText("VENUE_KEY")).toBeInTheDocument();
    expect(within(open).queryByText("None.")).toBeNull();
  });

  it("names the one file a profile writes, and the one its removal deletes", async () => {
    const installed = { ...TIGHT, installed: true, current: "1.0.0", adds: "vn_tight" };
    const api = () =>
      fakeApi({
        offers: PAIRED,
        catalog: listing([installed]),
        review: (request) => prepared(request, { kind: "profile", manifest: request.action === "remove" ? null : ({ kind: "profile", market_id: "vn_tight", file: "vn_tight.yaml" } as never) }),
      });
    const write = await review(api(), "install:kimnt93/vn-tight@1.0.0");
    expect(await within(write).findByText("It writes")).toBeInTheDocument();
    expect(within(write).getByText("vn_tight.yaml")).toBeInTheDocument();
    expect(within(write).getByText(WRITES_NOTE)).toBeInTheDocument();
    cleanup();
    const remove = await review(api(), "remove:kimnt93/vn-tight");
    expect(await within(remove).findByText("It deletes")).toBeInTheDocument();
    expect(within(remove).getByText("vn_tight.yaml")).toBeInTheDocument();
    expect(within(remove).getByText(REMOVES_NOTE)).toBeInTheDocument();
  });

  const FILE = ["# installed from kimnt93/vn-tight 1.0.0 folder", "market_id: vn_tight", "kind: spot", ...Array.from({ length: 11 }, (_, at) => `field_${at + 1}: ${at + 1}`), "# <script>alert(1)</script>"];
  const profile = (text: string) =>
    fakeApi({ offers: PAIRED, review: (request) => prepared(request, { kind: "profile", manifest: { market_id: "vn_tight", file: "vn_tight.yaml", path: "/srv/vth/profiles/vn_tight.yaml", text } }) });

  it("shows where a profile is written and the text of its file, all of it when asked, as characters", async () => {
    const text = `${FILE.join("\n")}\n`;
    const dialog = await review(profile(text), "install:kimnt93/vn-tight@1.0.0");
    expect(await within(dialog).findByText("No code runs")).toBeInTheDocument();
    expect(within(dialog).getByText("/srv/vth/profiles/vn_tight.yaml")).toBeInTheDocument();
    expect(within(dialog).queryByText("in your profiles folder")).toBeNull();
    expect(within(dialog).getByText("Market").parentElement).toHaveTextContent("vn_tight");
    const box = within(dialog).getByLabelText("vn_tight.yaml");
    expect(box.textContent).toBe(FILE.slice(0, 12).join("\n"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Show all vn_tight.yaml" }));
    expect(box.textContent).toBe(FILE.join("\n"));
    expect(dialog.querySelector("script")).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Show less vn_tight.yaml" }));
    expect(box.textContent).toBe(FILE.slice(0, 12).join("\n"));
    cleanup();
    const short = await review(profile("# a\nmarket_id: vn_tight\n"), "install:kimnt93/vn-tight@1.0.0");
    expect((await within(short).findByLabelText("vn_tight.yaml")).textContent).toBe("# a\nmarket_id: vn_tight");
    expect(within(short).queryByRole("button", { name: /^Show all/ })).toBeNull();
  });

  const request = (over: object) => ({ source: "dnse", market: "hose", interval: "1d", symbols: [] as string[], group: null as string | null, start: "2016-01-01", ...over });
  const dataset = (requests: ReturnType<typeof request>[], symbols: number | null) =>
    fakeApi({
      offers: PAIRED,
      review: (asked) => prepared(asked, { kind: "dataset", manifest: { hosts: ["https://vendor.example"], sends: "The symbols.", recipe: { requests, hosts: ["https://vendor.example"], limits: { requests: 4, symbols: 200 } }, symbols } }),
    });

  it("shows each download of a dataset and how much of the limits it uses", async () => {
    const dialog = await review(dataset([request({ symbols: ["AAA", "BBB"] }), request({ symbols: ["CCC"], start: "2018-01-01" })], 3), "install:equitysi/vn30-1d@1.0.0");
    const table = await within(dialog).findByRole("table", { name: /^Recipe of / });
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(table).toHaveTextContent("AAA, BBB");
    expect(within(dialog).getByText("2 of 4 requests")).toBeInTheDocument();
    expect(within(dialog).getByText("3 of 200 symbols")).toBeInTheDocument();
    expect(within(dialog).getByText("Past bars, once: a recipe never starts a live feed.")).toBeInTheDocument();
    expect(within(dialog).queryByText("No code runs")).toBeNull();
    cleanup();
    const group = await review(dataset([request({ group: "VN30" }), request({ symbols: ["AAA"] })], null), "install:equitysi/vn30-1d@1.0.0");
    expect(await within(group).findByText("The group VN30 is counted when it runs, 200 symbols at most")).toBeInTheDocument();
    expect(within(group).queryByText(/of 200 symbols$/)).toBeNull();
  });

  it("shows what it shows today for an answer without the file or the recipe", async () => {
    const older = (kind: string, manifest: object) => fakeApi({ offers: PAIRED, review: (asked) => prepared(asked, { kind, manifest: manifest as never }) });
    const file = await review(older("profile", { market_id: "vn_tight", file: "vn_tight.yaml" }), "install:kimnt93/vn-tight@1.0.0");
    expect(await within(file).findByText("in your profiles folder")).toBeInTheDocument();
    expect(within(file).queryByText("No code runs")).toBeNull();
    expect(within(file).queryByText("The file")).toBeNull();
    cleanup();
    const bars = await review(older("dataset", { hosts: ["https://vendor.example"], sends: "The symbols.", requests: 2 }), "install:equitysi/vn30-1d@1.0.0");
    expect(await within(bars).findByText("The symbols.")).toBeInTheDocument();
    expect(within(bars).queryByRole("table")).toBeNull();
    expect(within(bars).queryByText(/^Past bars, once/)).toBeNull();
  });

  it("says both reviews in Vietnamese", async () => {
    const found = [];
    for (const [api, id, seen] of [
      [profile(`${FILE.join("\n")}\n`), "kimnt93/vn-tight", "No code runs"],
      [dataset([request({ group: "VN30" }), request({ symbols: ["AAA"] })], null), "equitysi/vn30-1d", "The recipe"],
      [dataset([request({ symbols: ["AAA"] })], 1), "equitysi/vn30-1d", "1 of 200 symbols"],
    ] as const) {
      const dialog = await review(api, `install:${id}@1.0.0`);
      await within(dialog).findByText(seen);
      found.push(...missing(textsOf(dialog)));
      cleanup();
    }
    // Names, the commit, the repository and what the author wrote are data.
    const data = ["The symbols.", SHA, "https://github.com/EquitySI/vth-community", "kimnt93", "vn-tight", "vn_tight", "vn30-1d"];
    expect([...new Set(found)].filter((text) => !data.includes(text))).toEqual([]);
  });

  it("names what a removal stops, and still the accounts, in both languages", async () => {
    const pack = { ...EXEC, installed: true, current: "0.1.0" };
    const stops = [{ kind: "connector" as const, name: "okx" }, { kind: "source" as const, name: "okx" }];
    const api = fakeApi({ offers: PAIRED, catalog: listing([pack]), review: (request) => prepared(request, { kind: "connector", stops, accounts: ["okx:main"], accounts_error: null }) });
    const dialog = await review(api, "remove:equitysi.exec");
    expect(await within(dialog).findByText("The data source okx")).toBeInTheDocument();
    expect(within(dialog).getByText("The connector okx")).toBeInTheDocument();
    expect(within(dialog).queryByText(/^What it adds to vth/)).toBeNull();
    expect(within(dialog).getByText("This makes 1 account unavailable")).toBeInTheDocument();
    expect(within(dialog).getByText("okx:main")).toBeInTheDocument();
    const sentences = [
      "Its tab Yahoo chart in the left bar", "The connector okx", "The data source okx", "The execution algorithm twap",
      "The market profile tight_spot: a backtest that names it no longer runs", "The dataset vn30 and its bars: a backtest that reads it no longer runs",
    ];
    expect(missing(sentences)).toEqual([]);
    expect(missing(textsOf(dialog)).filter((text) => !["okx:main", "https://github.com/EquitySI/vth-community"].includes(text))).toEqual([]);
  });

  it("says a package needs a restart after its removal, and a page does not", async () => {
    const pack = { ...EXEC, installed: true, current: "0.1.0" };
    const api = () => fakeApi({ offers: PAIRED, catalog: listing([pack, HELD]), review: (request) => prepared(request, { kind: request.kind === "js" ? "js" : "execution" }) });
    expect(await within(await review(api(), "remove:equitysi.exec")).findByText(RESTART_TEXT)).toBeInTheDocument();
    cleanup();
    const page = await review(api(), "remove:equitysi/yahoo-chart");
    await within(page).findByText("What stops working");
    expect(within(page).queryByText(RESTART_TEXT)).toBeNull();
  });

  it.each([
    ["a built-in id", TIGHT, "'x' is the id of a built-in profile", "This profile cannot be installed: its id is a built-in one"],
    ["an id of an official profile", TIGHT, "binance_perp belongs to the official profile equitysi/binance-perp", "This profile cannot be installed: its id belongs to an official profile"],
    ["a file that is there", TIGHT, "the profiles folder already holds vn_tight.yaml", "This profile cannot be installed: a file with its id is there already"],
    ["a dataset", VN30, "the recipe names no host", "This dataset cannot be changed"],
    ["a package", EXEC, "the wheel is not signed", "This package cannot be changed"],
  ])("refuses %s under a title of its own, with Cancel and no Try again", async (_what, one, message, title) => {
    const api = fakeApi({ offers: PAIRED });
    api.prepare.mockRejectedValue(refused("INVALID", "check_failed", message));
    const dialog = await review(api, `install:${one.id}@${one.latest}`);
    expect(await within(dialog).findByText(title)).toBeInTheDocument();
    expect(within(dialog).getByText(message)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Try again/ })).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

  it("offers Try again when the call failed and may work the next time", async () => {
    const api = fakeApi();
    api.prepare.mockRejectedValueOnce(new ApiError({ code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }));
    const dialog = await review(api, "install:equitysi/yahoo-chart@1.1.0");
    fireEvent.click(await within(dialog).findByRole("button", { name: /^(Try|Review) again/ }));
    expect(await within(dialog).findByText("The symbols you chart, to the stream.")).toBeInTheDocument();
  });

  it("opens the tab of a page from the result of its install", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const dialog = await review(fakeApi(), "install:equitysi/yahoo-chart@1.1.0");
    fireEvent.click(await within(dialog).findByRole("button", { name: /^Install yahoo-chart 1\.1\.0/ }));
    await act(() => vi.advanceTimersByTimeAsync(1_100));
    expect(await within(dialog).findByText("Yahoo chart has its own tab in the left bar.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Open its tab" }));
    expect(where()).toBe("/plugins/equitysi/yahoo-chart");
  });

  it("calls the change of a dataset a download, to its end and when it fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi({ offers: PAIRED, review: (request) => prepared(request, { kind: "dataset" }) });
    api.job.mockResolvedValue({ state: "failed", stage: "install", result: null, error: "the host refused" });
    const dialog = await review(api, "install:equitysi/vn30-1d@1.0.0");
    fireEvent.click(await within(dialog).findByRole("button", { name: /^Download vn30-1d 1\.0\.0/ }));
    await act(() => vi.advanceTimersByTimeAsync(1_100));
    expect(await within(dialog).findByText("The download failed")).toBeInTheDocument();
  });
});

describe("the detail, opened from the marketplace", () => {
  const at = (id: string, more = "") => `/plugins/marketplace?item=${id}${more}`;

  it("goes back to the marketplace, and changes the plugin from its header", async () => {
    view(fakeApi({ catalog: listing([{ ...HELD, update_available: true, latest: "1.2.0", versions: [...HELD.versions, version("1.2.0")] }]) }), at(YAHOO.id));
    expect(await screen.findByRole("button", { name: "Pin yahoo-chart" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Version of yahoo-chart" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove yahoo-chart" }));
    expect(where()).toContain("change=remove:equitysi/yahoo-chart");
    cleanup();
    view(fakeApi(), at(YAHOO.id));
    await screen.findByRole("table", { name: "Versions of yahoo-chart" });
    fireEvent.click(screen.getByRole("button", { name: "Marketplace" }));
    expect(where()).toBe("/plugins/marketplace");
  });

  it("lists the versions with Install, Update and Roll back, the withdrawn ones only when asked", async () => {
    const one = { ...HELD, latest: "1.2.0", update_available: true, versions: [version("0.9.0", { yanked: true }), ...HELD.versions, version("1.2.0")] };
    view(fakeApi({ catalog: listing([one]) }), at(YAHOO.id));
    const table = await screen.findByRole("table", { name: "Versions of yahoo-chart" });
    expect(within(table).getByRole("button", { name: "Update yahoo-chart 1.2.0" })).toBeInTheDocument();
    expect(within(table).queryByText("0.9.0")).toBeNull();
    expect(within(table).queryByRole("button", { name: /1\.1\.0$/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show yanked" }));
    expect(within(screen.getByRole("table", { name: "Versions of yahoo-chart" })).getByText("0.9.0")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Roll back yahoo-chart 1.0.0" }));
    expect(where()).toContain("change=use:equitysi/yahoo-chart@1.0.0");
    cleanup();
    view(fakeApi(), at(YAHOO.id));
    expect(await screen.findByRole("button", { name: "Install yahoo-chart 1.0.0" })).toBeInTheDocument();
  });

  it("says when each version came out, and nothing where the repository does not say", async () => {
    const dated = { ...HELD, versions: [version("0.9.0"), version("1.0.0", { released_at: "2026-11-02T08:00:00Z" }), version("1.1.0", { installed: true, released_at: "2026-12-10T08:00:00Z" })] };
    view(fakeApi({ catalog: listing([dated]) }), at(YAHOO.id));
    const table = await screen.findByRole("table", { name: "Versions of yahoo-chart" });
    expect(within(table).getAllByRole("columnheader").map((one) => one.textContent)).toEqual(["Version", "State", "Released", "Action"]);
    const cells = () => within(table).getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("cell").at(-2)!.textContent);
    expect(cells()).toEqual(["2026-12-10", "2026-11-02", ""]);
    expect(screen.getByText("Released 2026-12-10")).toBeInTheDocument();
    cleanup();
    // The list's detail says it of the version its menu shows.
    view(fakeApi({ catalog: listing([dated]) }), `/plugins?item=${YAHOO.id}&version=1.0.0`);
    expect(await screen.findByText("Released 2026-11-02")).toBeInTheDocument();
    cleanup();
    view(fakeApi({ catalog: listing([dated]) }), `/plugins?item=${YAHOO.id}&version=0.9.0`);
    await screen.findByText("Install this entry");
    expect(screen.queryByText(/^Released/)).toBeNull();
    cleanup();
    // An older server sends no field, and a built-in profile stays part of vth.
    view(fakeApi(), at(BUILT_IN.id));
    expect(await screen.findByText("Part of vth")).toBeInTheDocument();
    expect(screen.queryByText(/^Released \d/)).toBeNull();
  });

  it("says what it adds and who stands behind it", async () => {
    view(fakeApi({ catalog: listing([HELD]) }), at(YAHOO.id));
    const adds = await boxOf("What it adds");
    expect(adds).toHaveTextContent("Adds its own tab to the left bar: Yahoo chart.");
    expect(adds).toHaveTextContent("/plugins/equitysi/yahoo-chart");
    expect(within(await boxOf("Facts")).getByText("Source")).toBeInTheDocument();
    fireEvent.click(within(adds).getByRole("button", { name: "Open its tab Yahoo chart" }));
    expect(where()).toBe("/plugins/equitysi/yahoo-chart");
    cleanup();
    view(fakeApi(), at(TIGHT.id));
    expect(await boxOf("What it adds")).toHaveTextContent("It is added to Profiles.");
    expect(screen.getByText("Community, by kimnt93")).toBeInTheDocument();
  });

  it("shows how far a running change is: its step, its bar and the last line of its log", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi({ offers: PAIRED, review: (request) => prepared(request, { kind: "dataset" }) });
    const running: ChangeJobState = { state: "running", stage: "install", percent: 40, log: ["first", "vn30-1d: 1,200 rows"], cancel: "closed", result: null, error: null };
    api.job.mockResolvedValue(running);
    view(api, at(VN30.id, `&change=install:${VN30.id}@1.0.0`));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(await within(dialog).findByRole("button", { name: /^Download vn30-1d/ }));
    await act(() => vi.advanceTimersByTimeAsync(0));
    await act(() => vi.advanceTimersByTimeAsync(1_100));
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(/^Downloading 1\.0\.0, step/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Progress of vn30-1d" })).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByText("vn30-1d: 1,200 rows")).toBeInTheDocument();
  });

  it("says the entry did not load and tries again, and says when it is slow", async () => {
    const api = fakeApi();
    api.catalog.mockRejectedValueOnce(new Error("The server did not answer"));
    view(api, at(YAHOO.id));
    expect(await screen.findByText("The entry did not load")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Try again/ }));
    expect(await boxOf("What it adds")).toBeInTheDocument();
    cleanup();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const slow = fakeApi();
    slow.catalog.mockImplementation(() => new Promise<never>(() => undefined));
    view(slow, at(YAHOO.id));
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(screen.getByText("Still working...")).toBeInTheDocument();
  });
});

describe("a pairing that ends far away", () => {
  it("does not read the offers again and again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi({ offers: PAIRED });
    view(api, "/plugins/marketplace");
    await cardOf("Yahoo chart");
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(api.offers).toHaveBeenCalledTimes(1);
  });
});
