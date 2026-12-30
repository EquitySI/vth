import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChangeJobState, ChangeOffers, JsPluginItem, PluginsApi } from "../src/api/plugins";
import { ApiError } from "../src/design/contract/common";
import { readPluginsAddress } from "../src/screens/plugins/address";
import { addedTo, checkedOf, newVersions, latestOf, NEWS_POLL_MS, RESTART_TEXT } from "../src/screens/plugins/news";
import { Plugins } from "../src/screens/plugins/Plugins";
import { EXEC, fakeApi, item, listing, offers, prepared, refused, SHA, TIGHT, VN30, YAHOO } from "../src/screens/plugins/testing";
import { missing, textsOf } from "./i18n-words";

// The Plugins page leftovers (UX11-20): a JS plugin that does not load, the repository line, the git command, the
// change modal on the install machine (percent, log, Cancel and too late, the restart, "Added to"), a new version that
// came out while the page was open, and the review facts of a package.

const NOW = "2026-12-15T11:00:00Z";
const CLICK = { changes: "click" as const, reason: null, message: null };
const ALL_CLICK: ChangeOffers = offers({ kinds: { js: CLICK, python: CLICK, profile: CLICK, dataset: CLICK }, ui_session: { paired: true, expires_at: "2099-01-01T00:15:00Z", can_pair: true } });
const NO_GIT: ChangeOffers = offers({ git: null, kinds: { ...offers().kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } });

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
        now={() => new Date(Date.parse(NOW) + (Date.now() - started)).toISOString()}
        copy={copy}
        address={readPluginsAddress(new URLSearchParams(location.search), location.pathname)}
        navigate={(address, options) => void navigate(address, options)}
      />
      <Where />
    </>
  );
}

let started = Date.now();
const where = () => screen.getByTestId("where").textContent;
const flush = () => act(() => vi.advanceTimersByTimeAsync(0));
/** What `query` finds once the answers that are on their way came: the clock stands still, so a slow machine changes nothing. */
async function find(query: () => HTMLElement): Promise<HTMLElement> {
  for (let turn = 0; turn < 50; turn += 1) {
    try {
      return query();
    } catch {
      await flush();
    }
  }
  return query();
}
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

function view(api: PluginsApi, at = "/plugins") {
  const copy = vi.fn();
  render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} copy={copy} />
    </MemoryRouter>,
  );
  return { copy };
}

const running = (over: Partial<ChangeJobState>): ChangeJobState => ({ state: "running", stage: "resolve", percent: 5, log: [], cancel: "open", result: null, error: null, ...over });

const broken = (over: Partial<JsPluginItem> = {}): JsPluginItem => ({
  id: YAHOO.id,
  name: "yahoo-chart",
  title: "Yahoo chart",
  version: "1.1.0",
  commit: SHA,
  entry: "index.html",
  icon: "chart",
  host_api: 1,
  permissions: ["market.read"],
  connect: [],
  sends: "",
  status: "broken",
  error: "vth-plugin.json is missing",
  ...over,
});

beforeEach(() => {
  vi.useFakeTimers();
  started = Date.now();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("what the page says around its list", () => {
  it("names the repository, when it was checked and at which commit", () => {
    expect(checkedOf(listing(), new Date(NOW))).toEqual({ when: "2 h ago", repo: "https://github.com/EquitySI/vth-community", commit: "3f9a7c1" });
    expect(checkedOf({ ...listing([]), checked_at: "" }, new Date(NOW))).toEqual({ when: null, repo: null, commit: "3f9a7c1" });
  });

  it("says where an installed profile or dataset went, and a page its own tab, and nothing for a package", () => {
    expect(addedTo(VN30)).toEqual({ text: "Added to Datasets: vn30-1d is in the list as a dataset.", address: "/research/datasets", open: "Open Datasets" });
    expect(addedTo(TIGHT)?.text).toBe("Added to Profiles: kimnt93/vn-tight is in the list as a community profile.");
    expect(addedTo(YAHOO)).toEqual({ text: "Yahoo chart has its own tab in the left bar.", address: "/plugins/equitysi/yahoo-chart", open: "Open its tab" });
    expect(addedTo(EXEC)).toBeNull();
  });

  it("finds the items whose latest version changed, never one new to the catalog", () => {
    const before = latestOf(listing([YAHOO, VN30]));
    expect(newVersions(before, listing([item({ latest: "1.2.0" }), VN30, TIGHT]))).toEqual([YAHOO.id]);
  });

  it("shows the repository line with Checked N ago, the URL and the commit", async () => {
    view(fakeApi());
    expect(await find(() => screen.getByText("Checked 2 h ago from"))).toBeInTheDocument();
    expect(screen.getAllByText("https://github.com/EquitySI/vth-community")).toHaveLength(2);
    expect(screen.getByText("at commit")).toBeInTheDocument();
    expect(screen.getByText("3f9a7c1")).toBeInTheDocument();
  });

  it("gives `git --version` to copy when this PC has no git", async () => {
    const { copy } = view(fakeApi({ offers: NO_GIT }), "/plugins/marketplace");
    const notice = (await find(() => screen.getByText(/Page plugins need git 2.43 or newer, and no git was found/))).closest("[role=status], [role=alert], section, div") as HTMLElement;
    expect(notice).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Copy.*Command that shows the git version|Command that shows the git version/ }));
    expect(copy).toHaveBeenCalledExactlyOnceWith("git --version");
  });
});

describe("a JS plugin that does not load", () => {
  it("reads Does not load with why, never Up to date, and Install again opens the review of its version", async () => {
    const api = fakeApi({ catalog: listing([item({ installed: true, current: "1.1.0" }), VN30]) });
    api.installedJs.mockResolvedValue([broken()]);
    view(api);
    const row = (await find(() => screen.getByText("Does not load"))).closest("tr") as HTMLElement;
    expect(within(row).getByText("vth-plugin.json is missing")).toBeInTheDocument();
    expect(within(row).queryByText("Up to date")).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Install again yahoo-chart" }));
    expect(where()).toBe("/plugins?change=install:equitysi/yahoo-chart@1.1.0");
  });

  it("reads Up to date again once the host loads it", async () => {
    const api = fakeApi({ catalog: listing([item({ installed: true, current: "1.1.0" })]) });
    api.installedJs.mockResolvedValue([broken({ status: "ok", error: null })]);
    view(api);
    expect(await find(() => screen.getByText("Up to date"))).toBeInTheDocument();
    expect(screen.queryByText("Does not load")).toBeNull();
  });
});

describe("a new version while the page is open", () => {
  it("reads the catalog again every few minutes and says which version came out, until dismissed", async () => {
    const api = fakeApi();
    view(api, "/plugins/marketplace");
    await find(() => screen.getByText("Yahoo chart"));
    expect(api.catalog).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("A new version came out")).toBeNull();
    api.catalog.mockResolvedValue(listing([item({ latest: "1.2.0" }), VN30]));
    await tick(NEWS_POLL_MS);
    expect(api.catalog).toHaveBeenCalledTimes(2);
    expect(await find(() => screen.getByText("A new version came out"))).toBeInTheDocument();
    expect(screen.getByText("yahoo-chart 1.2.0")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("A new version came out")).toBeNull();
  });
});

describe("the change modal on the install machine", () => {
  async function applyPackage(api: ReturnType<typeof fakeApi>) {
    view(api, `/plugins/marketplace?change=install:${EXEC.id}@0.1.0`);
    const dialog = await find(() => screen.getByRole("dialog"));
    fireEvent.click(await find(() => within(dialog).getByRole("checkbox", { name: /runs code on this computer/ })));
    fireEvent.click(within(dialog).getByRole("button", { name: /^Install exec 0\.1\.0/ }));
    await flush();
    return dialog;
  }

  it("shows the review facts of a package: its distribution, what it imports as and its contract revision", async () => {
    const api = fakeApi({
      offers: ALL_CLICK,
      review: (request) => prepared(request, { kind: "execution", runs_code: true, distribution: "vector-trading-exec", imports_as: "vth.community_equitysi.exec", contract_revision: 3 }),
    });
    view(api, `/plugins/marketplace?change=install:${EXEC.id}@0.1.0`);
    const dialog = await find(() => screen.getByRole("dialog"));
    expect(await find(() => within(dialog).getByText("Distribution"))).toBeInTheDocument();
    expect(within(dialog).getByText("vector-trading-exec")).toBeInTheDocument();
    expect(within(dialog).getByText("Imports as")).toBeInTheDocument();
    expect(within(dialog).getByText("vth.community_equitysi.exec")).toBeInTheDocument();
    expect(within(dialog).getByText("Contract revision")).toBeInTheDocument();
    expect(within(dialog).getByText("3")).toBeInTheDocument();
  });

  it("follows the percent and the log, answers Cancel with too late once it installs, and ends with the restart", async () => {
    const api = fakeApi({ offers: ALL_CLICK, review: (request) => prepared(request, { kind: "execution", runs_code: true }) });
    api.job.mockResolvedValue(running({ stage: "stage", percent: 30, log: ["stage: unpacking the wheel into a stage"] }));
    const dialog = await applyPackage(api);
    await tick(1_000);
    const bar = within(dialog).getByRole("progressbar", { name: "Install progress of exec" });
    expect(bar).toHaveAttribute("aria-valuenow", "30");
    expect(within(dialog).getByRole("log", { name: "Install log of exec" })).toHaveTextContent("stage: unpacking the wheel into a stage");
    expect(within(dialog).queryByText(/cannot be cancelled while it runs/)).toBeNull();
    // It installs: a cancel is refused as too late, and the button turns off.
    api.job.mockResolvedValue(running({ stage: "install", percent: 70, cancel: "closed" }));
    await tick(1_000);
    api.cancel.mockRejectedValue(refused("BUSY", "too_late", "the change is installing; it can no longer be cancelled"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel the change" }));
    await flush();
    expect(api.cancel).toHaveBeenCalledExactlyOnceWith("job-1");
    expect(within(dialog).getByText("Too late to cancel: it is installing")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Cancel the change" })).toBeDisabled();
    api.job.mockResolvedValue({ state: "succeeded", stage: "verify", percent: 100, log: ["verify: checking the install"], cancel: "closed", result: { restart_required: true }, error: null });
    await tick(1_000);
    expect(within(dialog).getByText("Installed exec 0.1.0")).toBeInTheDocument();
    expect(within(dialog).getByText("Restart needed")).toBeInTheDocument();
    expect(within(dialog).getByText(RESTART_TEXT)).toBeInTheDocument();
    expect(within(dialog).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  });

  it("stops a job when Cancel comes before it installs, and says nothing was changed", async () => {
    const api = fakeApi({ offers: ALL_CLICK, review: (request) => prepared(request, { kind: "execution", runs_code: true }) });
    api.job.mockResolvedValue(running({ stage: "inspect", percent: 15 }));
    const dialog = await applyPackage(api);
    await tick(1_000);
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel the change" }));
    expect(within(dialog).getByRole("button", { name: "Cancelling..." })).toBeInTheDocument();
    await flush();
    api.job.mockResolvedValue({ state: "cancelled", stage: "inspect", percent: 15, log: [], cancel: "closed", result: null, error: "the change was cancelled; nothing was installed" });
    await tick(1_000);
    expect(within(dialog).getByText("Cancelled")).toBeInTheDocument();
    expect(within(dialog).getByText("Nothing was changed: the change stopped before it installed.")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Cancel the change|Cancelling/ })).toBeNull();
  });

  it("keeps how a job ended when its cancel is answered after it", async () => {
    const api = fakeApi({ offers: ALL_CLICK, review: (request) => prepared(request, { kind: "execution", runs_code: true }) });
    api.job.mockResolvedValue(running({ stage: "check", percent: 55 }));
    const dialog = await applyPackage(api);
    await tick(1_000);
    let answer: (error: unknown) => void = () => undefined;
    api.cancel.mockReturnValue(new Promise<ChangeJobState>((_done, fail) => (answer = fail)));
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel the change" }));
    api.job.mockResolvedValue({ state: "succeeded", stage: "verify", percent: 100, log: [], cancel: "closed", result: { restart_required: false }, error: null });
    await tick(1_000);
    answer(new ApiError({ code: "BUSY", message: "the change job ended: succeeded", problems: [{ field: "reason", message: "job_done" }], retryable: false, command: null }));
    await flush();
    expect(within(dialog).getByText("Installed exec 0.1.0")).toBeInTheDocument();
    expect(within(dialog).queryByText("Restart needed")).toBeNull();
  });

  it("says Added to Datasets with Open Datasets once a dataset is installed", async () => {
    const api = fakeApi({ offers: ALL_CLICK, review: (request) => prepared(request, { kind: "dataset" }) });
    view(api, `/plugins/marketplace?change=install:${VN30.id}@1.0.0`);
    const dialog = await find(() => screen.getByRole("dialog"));
    fireEvent.click(await find(() => within(dialog).getByRole("button", { name: /^Download vn30-1d 1\.0\.0/ })));
    await flush();
    await tick(1_000);
    expect(within(dialog).getByText("Downloaded vn30-1d 1.0.0")).toBeInTheDocument();
    expect(within(dialog).getByText("Added to Datasets: vn30-1d is in the list as a dataset.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Open Datasets" }));
    expect(where()).toBe("/research/datasets");
  });
});

describe("words", () => {
  it("every text of the new states has a Vietnamese entry", async () => {
    // Data of the fixtures (titles, summaries, the commit, the error the host gave, the address probe): not words.
    const data = new Set([...listing().entries.flatMap((one) => [one.title, one.summary]), "vth-plugin.json is missing", "yahoo-chart 1.2.0", SHA, YAHOO.repo_url, "x-y", "x.y"]);
    const found = new Set<string>();
    const collect = () => {
      for (const text of missing(textsOf(document.body))) {
        if (!data.has(text) && !/^[0-9a-f]{7}$/.test(text) && !text.startsWith("/plugins")) found.add(text);
      }
    };
    // The list: the repository line, no git, a plugin that does not load, a new version.
    const api = fakeApi({ offers: NO_GIT, catalog: listing([item({ installed: true, current: "1.1.0" }), VN30]) });
    api.installedJs.mockResolvedValue([broken()]);
    view(api);
    await find(() => screen.getByText("Does not load"));
    api.catalog.mockResolvedValue(listing([item({ installed: true, current: "1.1.0", latest: "1.2.0" }), VN30]));
    await tick(NEWS_POLL_MS);
    await find(() => screen.getByText("A new version came out"));
    collect();
    cleanup();
    // The modal: running, too late, the restart; a cancel; Added to Profiles.
    const pkg = fakeApi({ offers: ALL_CLICK, review: (request) => prepared(request, { kind: "execution", runs_code: true, distribution: "x-y", imports_as: "x.y", contract_revision: 1 }) });
    view(pkg, `/plugins/marketplace?change=install:${EXEC.id}@0.1.0`);
    let dialog = await find(() => screen.getByRole("dialog"));
    collect();
    fireEvent.click(await find(() => within(dialog).getByRole("checkbox", { name: /runs code on this computer/ })));
    pkg.job.mockResolvedValue(running({ stage: "install", percent: 70, log: ["install: installing"] }));
    pkg.cancel.mockRejectedValue(refused("BUSY", "too_late", "x"));
    fireEvent.click(within(dialog).getByRole("button", { name: /^Install exec 0\.1\.0/ }));
    await flush();
    await tick(1_000);
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel the change" }));
    await flush();
    collect();
    pkg.job.mockResolvedValue({ state: "succeeded", stage: "verify", percent: 100, log: [], cancel: "closed", result: { restart_required: true }, error: null });
    await tick(1_000);
    collect();
    cleanup();
    const profile = fakeApi({ offers: ALL_CLICK, review: (request) => prepared(request, { kind: "profile" }) });
    profile.job.mockResolvedValue({ state: "cancelled", stage: "inspect", percent: 15, log: [], cancel: "closed", result: null, error: "x" });
    view(profile, `/plugins/marketplace?change=install:${TIGHT.id}@1.0.0`);
    dialog = await find(() => screen.getByRole("dialog"));
    fireEvent.click(await find(() => within(dialog).getByRole("button", { name: /^Install kimnt93\/vn-tight 1\.0\.0/ })));
    await flush();
    await tick(1_000);
    collect();
    expect([...found].sort()).toEqual([]);
  });
});
