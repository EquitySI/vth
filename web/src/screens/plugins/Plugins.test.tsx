import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { CatalogTier, PluginsApi } from "../../api/plugins";
import { LanguageProvider } from "../../i18n";
import { readPluginsAddress } from "./address";
import { ChangeDialog, type ChangeDialogProps } from "./ChangeDialog";
import { NO_TICKS, reviewOf, type ChangeFlow, type ChangePhase, type Job } from "./change";
import { NOT_LOCAL, NO_TERMINAL } from "./model";
import { Plugins } from "./Plugins";
import { DNSE, fakeApi, item, listing, offers, prepared, refused, SHA } from "./testing";

// The Plugins screen against a fake API: the review modal, its boxes, Cancel, and the states with no change control.

function Where() {
  const location = useLocation();
  return <p data-testid="where">{`${location.pathname}${location.search}`}</p>;
}

function Harness({ api, copy }: { api: PluginsApi; copy: (text: string) => void }) {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <Plugins
        api={api}
        now={() => new Date().toISOString()}
        copy={copy}
        address={readPluginsAddress(new URLSearchParams(location.search), location.pathname)}
        navigate={(address, options) => void navigate(address, options)}
      />
      <Where />
    </>
  );
}

function view(api: PluginsApi, at = "/plugins") {
  const copy = vi.fn();
  render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} copy={copy} />
    </MemoryRouter>,
  );
  return { copy };
}

const dialog = () => screen.findByRole("dialog");
const MARKET = "/plugins/marketplace";
/** The two pages of the catalog, installed: the rows of the list. */
const HELD = [item({ installed: true, current: "1.0.0", update_available: true }), { ...DNSE, installed: true, current: "1.2.0" }];

async function openVersion(name: string, version: string) {
  fireEvent.click(await screen.findByRole("button", { name: `Version of ${name}` }));
  fireEvent.click(screen.getByRole("menuitem", { name: new RegExp(`^${version.replace(/\./g, "\\.")}`) }));
}

describe("the kinds", () => {
  it("shows exactly the kinds on the marketplace: its filter and every card's chip", async () => {
    // A listing of every catalog kind: a page (js), a package dataset (source), a connector, an execution
    // algorithm, profiles and a dataset recipe.
    const entries = [...listing().entries, item({ id: "kimnt93.dnse", name: "kimnt93.dnse", kind: "source", title: "DNSE source", folder: "dataset/kimnt93/dnse" }), item({ id: "kimnt93.ssi", name: "kimnt93.ssi", kind: "connector", title: "SSI connector", folder: "connector/kimnt93/ssi" })];
    view(fakeApi({ catalog: listing(entries) }), "/plugins/marketplace");
    const filter = await screen.findByRole("group", { name: "Kind" });
    const words = within(filter)
      .getAllByRole("button")
      .map((button) => button.textContent?.replace(/\d+$/, ""));
    // No entry is an execution profile, so its filter is not offered.
    expect(words).toEqual(["Market profile", "Connector", "Dataset", "Execution algorithm", "Chat harness", "Page"]);
    const chips = [...document.querySelectorAll("[data-kind]")].map((chip) => chip.getAttribute("data-kind"));
    expect(new Set(chips)).toEqual(new Set(["profile", "connector", "dataset", "execution", "page"]));
    expect(document.body.textContent).not.toMatch(/\bBroker\b|\bJS\b/);
  });
});

describe("the list", () => {
  it("shows Official for equitysi and Community for any other owner", async () => {
    view(fakeApi({ catalog: listing(HELD) }));
    const yahoo = (await screen.findByText("Yahoo chart")).closest("tr");
    const dnse = screen.getByText("DNSE data").closest("tr");
    expect(yahoo).not.toBeNull();
    expect(within(yahoo as HTMLElement).getByText(/Official/)).toBeInTheDocument();
    expect(within(dnse as HTMLElement).getByText("Community")).toBeInTheDocument();
    expect(within(dnse as HTMLElement).queryByText(/Official/)).toBeNull();
  });

  it("shows a package, a profile and a dataset with the command line, Copy and why, and no Install", async () => {
    const api = fakeApi();
    const { copy } = view(api, "/plugins/marketplace");
    await screen.findByText("Execution algorithms");
    expect(screen.getAllByText(NO_TERMINAL).length).toBe(1);
    const exec = screen.getByText("Execution algorithms").closest("article") as HTMLElement;
    expect(within(exec).getByText("vth plugins install equitysi/exec --version 0.1.0")).toBeInTheDocument();
    expect(within(exec).queryByRole("button", { name: /^Install/ })).toBeNull();
    fireEvent.click(within(exec).getByRole("button", { name: /^Copy/ }));
    expect(copy).toHaveBeenCalledWith("vth plugins install equitysi/exec --version 0.1.0");
    const tight = screen.getByText("VN tight").closest("article") as HTMLElement;
    expect(within(tight).getByText("vth plugins install kimnt93/vn-tight --version 1.0.0")).toBeInTheDocument();
    const built = screen.getByText("Binance spot").closest("article") as HTMLElement;
    expect(within(built).getByText("Part of vth")).toBeInTheDocument();
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("shows no change control at all on a page that is not the PC's own", async () => {
    view(fakeApi({ catalog: listing(HELD), offers: offers({ local: false }) }));
    await screen.findByText("Yahoo chart");
    expect(screen.getByText("This page cannot change plugins")).toBeInTheDocument();
    expect(screen.getByText(NOT_LOCAL)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Version of/ })).toBeNull();
  });

  it("says why when git is missing, and offers no Install for a JS plugin", async () => {
    const base = offers();
    view(fakeApi({ offers: offers({ git: null, kinds: { ...base.kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } }) }), MARKET);
    await screen.findByText("Yahoo chart");
    expect(screen.getByText(/no git was found on this PC/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(screen.getByText("vth plugins install equitysi/yahoo-chart --version 1.1.0")).toBeInTheDocument();
  });

  it("shows the description of an entry as text, never as markup", async () => {
    view(fakeApi({ catalog: listing([item({ summary: "<script>alert(1)</script><b>bold</b>", installed: true, current: "1.1.0" })]) }));
    expect(await screen.findByText("<script>alert(1)</script><b>bold</b>")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
  });
});

describe("the review", () => {
  it("prepares an install of the latest, shows hosts, sends and commit, and applies only on its own button", async () => {
    const api = fakeApi();
    view(api, MARKET);
    fireEvent.click(await screen.findByRole("button", { name: "Install yahoo-chart" }));
    const modal = await dialog();
    await within(modal).findByText("stream.example.com", { exact: false });
    expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "install", name: "equitysi/yahoo-chart", version: "1.1.0" }, expect.anything());
    expect(within(modal).getByText("The symbols you chart, to the stream.")).toBeInTheDocument();
    expect(within(modal).getByText(SHA)).toBeInTheDocument();
    expect(api.apply).not.toHaveBeenCalled();
    fireEvent.click(within(modal).getByRole("button", { name: "Install yahoo-chart 1.1.0 (3f9a7c1)" }));
    await waitFor(() => expect(api.apply).toHaveBeenCalledWith("confirm-1"));
    expect(api.apply).toHaveBeenCalledTimes(1);
  });

  it("changes nothing on Cancel", async () => {
    const api = fakeApi();
    view(api, "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const modal = await dialog();
    await within(modal).findByText(SHA);
    fireEvent.click(within(modal).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByTestId("where")).toHaveTextContent(/^\/plugins$/);
    expect(api.apply).not.toHaveBeenCalled();
    expect(api.pin).not.toHaveBeenCalled();
  });

  it("installs a chosen version from the version menu", async () => {
    const api = fakeApi();
    view(api, MARKET);
    await openVersion("yahoo-chart", "1.0.0");
    await dialog();
    expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "install", name: "equitysi/yahoo-chart", version: "1.0.0" }, expect.anything());
  });

  it("rolls back with use when the older version is in the plugin folder already", async () => {
    const installed = item({
      installed: true,
      current: "1.1.0",
      versions: [
        { version: "1.0.0", yanked: false, folder: "a", commit: null, built_in: null, installed: true },
        { version: "1.1.0", yanked: false, folder: "b", commit: null, built_in: null, installed: true },
      ],
    });
    const api = fakeApi({ catalog: listing([installed]) });
    view(api);
    await openVersion("yahoo-chart", "1.0.0");
    await dialog();
    expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "use", name: "equitysi/yahoo-chart", version: "1.0.0" }, expect.anything());
  });

  it("asks for its own box before a widened update", async () => {
    const installed = item({ installed: true, current: "1.0.0", update_available: true });
    const api = fakeApi({
      catalog: listing([installed]),
      review: (request) => prepared(request, { from_version: "1.0.0", widened: { permissions: ["system.read"], hosts: ["https://extra.example.com"] } }),
    });
    view(api);
    fireEvent.click(await screen.findByRole("button", { name: "Update to 1.1.0 yahoo-chart" }));
    const modal = await dialog();
    const main = await within(modal).findByRole("button", { name: "Update yahoo-chart to 1.1.0 (3f9a7c1)" });
    expect(within(modal).getByText("Widened: this update asks for more")).toBeInTheDocument();
    expect(within(modal).getByText("extra.example.com", { exact: false })).toBeInTheDocument();
    expect(main).toBeDisabled();
    fireEvent.click(main);
    expect(api.apply).not.toHaveBeenCalled();
    fireEvent.click(within(modal).getByRole("checkbox", { name: "I accept the added permissions and hosts" }));
    expect(main).toBeEnabled();
  });

  it("lists a yanked version only with Show yanked, sends allow_yanked and asks for its box", async () => {
    const api = fakeApi({ review: (request) => prepared(request, { yanked: true, to_version: "1.0.0" }) });
    view(api, MARKET);
    fireEvent.click(await screen.findByRole("button", { name: "Version of kimnt93/dnse-data" }));
    expect(screen.queryByRole("menuitem", { name: /^1\.0\.0/ })).toBeNull();
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: /Show yanked/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("show=yanked"));
    await openVersion(DNSE.id, "1.0.0");
    const modal = await dialog();
    expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "install", name: "kimnt93/dnse-data", version: "1.0.0", allow_yanked: true }, expect.anything());
    const main = await within(modal).findByRole("button", { name: "Install kimnt93/dnse-data 1.0.0 (3f9a7c1)" });
    expect(within(modal).getByText("Yanked version, chosen on purpose")).toBeInTheDocument();
    expect(main).toBeDisabled();
    fireEvent.click(within(modal).getByRole("checkbox", { name: "I chose this withdrawn version on purpose" }));
    expect(main).toBeEnabled();
  });

  it("labels a worker plugin's review, and not an iframe plugin's", async () => {
    const label = "Runs without a page: can read system and usage data and cannot send it anywhere";
    const manifest = { permissions: ["system.read"], connect: [], sends: "Nothing.", host_api: 4, runtime: "worker" };
    const api = fakeApi({ review: (request) => prepared(request, { manifest }) });
    view(api, "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const modal = await dialog();
    expect(await within(modal).findByText(label)).toBeInTheDocument();
    cleanup();
    view(fakeApi(), "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const plain = await dialog();
    await within(plain).findByRole("button", { name: /^Install yahoo-chart/ });
    expect(within(plain).queryByText(label)).toBeNull();
  });

  it("shows the code banner and its box before code that runs", async () => {
    const api = fakeApi({ review: (request) => prepared(request, { runs_code: true }) });
    view(api, "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const modal = await dialog();
    const main = await within(modal).findByRole("button", { name: /^Install yahoo-chart/ });
    expect(within(modal).getByText("This runs code on this computer with your rights")).toBeInTheDocument();
    expect(main).toBeDisabled();
    fireEvent.click(within(modal).getByRole("checkbox", { name: /runs code on this computer with my rights/ }));
    expect(main).toBeEnabled();
  });

  it("names the accounts a removal makes unavailable before its button, and asks with today's request", async () => {
    const installed = item({ installed: true, current: "1.1.0" });
    const lost = { accounts: ["binance:main", "binance-demo:try"], accounts_error: null };
    const api = fakeApi({ catalog: listing([installed]), review: (request) => prepared(request, lost) });
    view(api, "/plugins?change=remove:equitysi/yahoo-chart");
    const modal = await dialog();
    expect(await within(modal).findByText("This makes 2 accounts unavailable")).toBeInTheDocument();
    expect(within(modal).getByText("binance:main")).toBeInTheDocument();
    expect(within(modal).getByText("binance-demo:try")).toBeInTheDocument();
    expect(within(modal).getByRole("button", { name: "Remove yahoo-chart" })).toBeEnabled();
    expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "remove", name: "equitysi/yahoo-chart" }, expect.anything());
    expect(api.apply).not.toHaveBeenCalled();
  });

  it("says when the accounts of a plugin are not known, and names none for a plugin without one", async () => {
    const installed = item({ installed: true, current: "1.1.0" });
    let error: string | null = "the plugin 'equitysi.x' does not load: no module";
    const api = fakeApi({ catalog: listing([installed]), review: (request) => prepared(request, { accounts: [], accounts_error: error }) });
    view(api, "/plugins?change=remove:equitysi/yahoo-chart");
    expect(await screen.findByText("The accounts that use this plugin are not known")).toBeInTheDocument();
    expect(screen.getByText(/does not load/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Remove yahoo-chart" })).toBeEnabled();
    cleanup();
    error = null;
    view(api, "/plugins?change=remove:equitysi/yahoo-chart");
    expect(await screen.findByText("What stops working")).toBeInTheDocument();
    expect(screen.queryByText(/unavailable$/)).toBeNull();
  });

  it("removes only after its own button, and follows the job to its end", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const installed = item({ installed: true, current: "1.1.0" });
      const api = fakeApi({ catalog: listing([installed]) });
      view(api);
      fireEvent.click(await screen.findByRole("button", { name: "More for yahoo-chart" }));
      fireEvent.click(screen.getByRole("menuitem", { name: /^Remove/ }));
      const modal = await dialog();
      expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "remove", name: "equitysi/yahoo-chart" }, expect.anything());
      fireEvent.click(await within(modal).findByRole("button", { name: "Remove yahoo-chart" }));
      await waitFor(() => expect(api.apply).toHaveBeenCalledTimes(1));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_100);
      });
      expect(api.job).toHaveBeenCalledWith("job-1");
      expect(await within(modal).findByText("Removed yahoo-chart")).toBeInTheDocument();
      expect(api.catalog.mock.calls.length).toBeGreaterThan(1);
      // Done closes the review, and the row needs no strip of a change the person watched end.
      fireEvent.click(within(modal).getByRole("button", { name: "Done" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(screen.queryByText("Removed yahoo-chart")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says the review expired and reads it again, never applying the old one", async () => {
    const api = fakeApi();
    api.apply.mockRejectedValueOnce(refused("FORBIDDEN", "confirm_expired", "the confirmation expired"));
    view(api, "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const modal = await dialog();
    fireEvent.click(await within(modal).findByRole("button", { name: /^Install yahoo-chart/ }));
    expect(await within(modal).findByText("This review expired")).toBeInTheDocument();
    expect(within(modal).getByText("Nothing was changed.")).toBeInTheDocument();
    fireEvent.click(within(modal).getByRole("button", { name: "Review again" }));
    await waitFor(() => expect(api.prepare).toHaveBeenCalledTimes(2));
    expect(api.apply).toHaveBeenCalledTimes(1);
  });

  it("opens no review from an address for a kind that does not change by click", async () => {
    const api = fakeApi();
    view(api, "/plugins/marketplace?change=install:equitysi.exec@0.1.0");
    await screen.findByText("Execution algorithms");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("pins and unpins with one click and no review", async () => {
    const api = fakeApi({ catalog: listing([item({ installed: true, current: "1.1.0" }), DNSE]) });
    view(api);
    fireEvent.click(await screen.findByRole("button", { name: "More for yahoo-chart" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Pin/ }));
    await waitFor(() => expect(api.pin).toHaveBeenCalledWith("equitysi/yahoo-chart", "1.1.0", "js"));
    expect(api.prepare).not.toHaveBeenCalled();
  });
});

// Two plugins with one title: the shown name and the mark tell them apart.
const TWINS = [
  item({ id: "equitysi/demo", name: "demo", title: "Demo", installed: true, current: "1.0.0", update_available: true }),
  item({ id: "kimnt93/demo", owner: "kimnt93", tier: "community", name: "demo", title: "Demo", installed: true, current: "1.0.0", update_available: true }),
];

describe("the name of a plugin", () => {
  it.each(["/plugins", "/plugins/marketplace"])("tells two plugins of one title apart on %s: the row and the names of its buttons", async (at) => {
    view(fakeApi({ catalog: listing(TWINS) }), at);
    const [official, community] = (await screen.findAllByText("Demo")).map((title) => title.closest("tr, article") as HTMLElement) as [HTMLElement, HTMLElement];
    const name = (row: HTMLElement) => row.querySelector("[translate=no][dir=ltr]")?.textContent;
    expect(name(official)).toBe("demo");
    expect(within(official).getByText("Official - EquitySI")).toBeInTheDocument();
    expect(name(community)).toBe("kimnt93/demo");
    expect(within(community).getByText("Community")).toBeInTheDocument();
    const update = at === "/plugins" ? "Update to 1.1.0" : "Update";
    for (const [row, shown] of [[official, "demo"], [community, "kimnt93/demo"]] as const) {
      expect(within(row).getByRole("button", { name: `${update} ${shown}` })).toBeInTheDocument();
      expect(within(row).getByRole("button", { name: `Version of ${shown}` })).toBeInTheDocument();
    }
  });

  it("keeps the full id for an equitysi plugin the server calls community", async () => {
    view(fakeApi({ catalog: listing([item({ tier: "community" })]) }), MARKET);
    const install = await screen.findByRole("button", { name: "Install equitysi/yahoo-chart" });
    expect(within(install.closest("article") as HTMLElement).queryByText(/Official/)).toBeNull();
  });

  it("is the same in Vietnamese, with the mark in words of that language", async () => {
    render(
      <LanguageProvider initial="vi">
        <MemoryRouter initialEntries={["/plugins"]}>
          <Harness api={fakeApi({ catalog: listing(TWINS) })} copy={() => undefined} />
        </MemoryRouter>
      </LanguageProvider>,
    );
    expect(await screen.findByRole("button", { name: "Phiên bản của demo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Phiên bản của kimnt93/demo" })).toBeInTheDocument();
    expect(screen.getByText("Chính thức - EquitySI")).toBeInTheDocument();
    expect(screen.getByText("Cộng đồng")).toBeInTheDocument();
  });
});

describe("the dialog of a change", () => {
  const ID = "equitysi/yahoo-chart";
  const review = reviewOf(prepared({ kind: "js", action: "install", name: ID, version: "1.1.0" }, { yanked: true }), "install", ID);
  const job = (state: Job["state"]): Job => ({ id: "j", kind: "js", request: { action: "install", id: ID, version: "1.1.0" }, state, stage: "stage", error: null });
  const refusal = { kind: "stale" as const, message: "x" };
  const error = { code: "NETWORK", message: "x", problems: [], retryable: true, command: null };
  const STEPS: [string, ChangePhase][] = [
    ["pairing", { step: "pairing", pairing: { state: "asking" } }],
    ["preparing", { step: "preparing" }],
    ["review", { step: "review", review, ticks: NO_TICKS }],
    ["applying", { step: "applying", review, ticks: NO_TICKS }],
    ["running job", { step: "job", review, job: job("running") }],
    ["done job", { step: "job", review, job: job("succeeded") }],
    ["refused", { step: "refused", review, refusal }],
    ["error", { step: "error", error }],
  ];

  function open(phase: ChangePhase, tier: CatalogTier | null, lang: "en" | "vi" = "en") {
    const none = () => undefined;
    const flow: ChangeFlow = { key: "k", slow: false, phase };
    const props: ChangeDialogProps = {
      flow, tier, address: { action: "install", id: ID, version: "1.1.0" }, current: null, cli: `vth plugins install ${ID} --version 1.1.0`, copied: null, pairedUntil: null,
      item: tier ? item({ tier }) : null, onClose: none, onTick: none, onApply: none, onReviewAgain: none, onCopy: none, onConfirmCode: none, onAskCode: none,
    };
    render(<LanguageProvider initial={lang}><ChangeDialog {...props} /></LanguageProvider>);
    return screen.getByRole("dialog");
  }
  /** The text of the dialog under its title and Close. */
  const body = (modal: HTMLElement) => within(modal).getByRole("region").textContent ?? "";

  it.each(STEPS)("has the mark as its first line and the shown name in its title: %s", (_step, phase) => {
    const official = open(phase, "official");
    expect(within(official).getByRole("heading", { level: 2 })).toHaveTextContent(/^Install yahoo-chart 1\.1\.0$/);
    expect(body(official)).toMatch(/^Official - EquitySI/);
    expect(official.textContent?.replace(/vth plugins install equitysi\/yahoo-chart/g, "")).not.toContain(ID);
    cleanup();
    const community = open(phase, "community");
    expect(within(community).getByRole("heading", { level: 2 })).toHaveTextContent(/^Install equitysi\/yahoo-chart 1\.1\.0$/);
    expect(body(community)).toMatch(/^Community/);
  });

  it("has the full id and no mark while the tier is not known", () => {
    const modal = open({ step: "preparing" }, null);
    expect(within(modal).getByRole("heading", { level: 2 })).toHaveTextContent("Install equitysi/yahoo-chart 1.1.0");
    expect(modal.querySelector("[data-tier]")).toBeNull();
  });

  it("says the result and the name of its progress with the shown name", () => {
    const modal = open({ step: "job", review, job: job("succeeded") }, "official");
    expect(within(modal).getByText("Installed yahoo-chart 1.1.0")).toBeInTheDocument();
    expect(within(modal).getByRole("progressbar", { name: "Install progress of yahoo-chart" })).toBeInTheDocument();
  });

  it("is in Vietnamese with the same name", () => {
    const modal = open({ step: "review", review, ticks: NO_TICKS }, "official", "vi");
    expect(within(modal).getByRole("heading", { level: 2 })).toHaveTextContent("Cài yahoo-chart 1.1.0");
    expect(body(modal)).toMatch(/^Chính thức - EquitySI/);
    expect(within(modal).getByRole("button", { name: "Cài yahoo-chart 1.1.0 (3f9a7c1)" })).toBeInTheDocument();
  });
});
