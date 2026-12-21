import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { PluginsApi } from "../../api/plugins";
import { readPluginsAddress } from "./address";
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

async function openVersion(title: string, version: string) {
  fireEvent.click(await screen.findByRole("button", { name: `Version of ${title}` }));
  fireEvent.click(screen.getByRole("menuitem", { name: new RegExp(`^${version.replace(/\./g, "\\.")}`) }));
}

describe("the kinds", () => {
  it("shows exactly the five kinds on the marketplace: its filter and every card's chip", async () => {
    // A listing of every catalog kind: a page (js), a package dataset (source), a connector, an execution
    // algorithm, profiles and a dataset recipe.
    const entries = [...listing().entries, item({ id: "kimnt93.dnse", name: "kimnt93.dnse", kind: "source", title: "DNSE source", folder: "dataset/kimnt93/dnse" }), item({ id: "kimnt93.ssi", name: "kimnt93.ssi", kind: "connector", title: "SSI connector", folder: "connector/kimnt93/ssi" })];
    view(fakeApi({ catalog: listing(entries) }), "/plugins/marketplace");
    const filter = await screen.findByRole("group", { name: "Kind" });
    const words = within(filter)
      .getAllByRole("button")
      .map((button) => button.textContent?.replace(/\d+$/, ""));
    expect(words).toEqual(["Profile", "Connector", "Dataset", "Execution", "Page"]);
    const chips = [...document.querySelectorAll("[data-kind]")].map((chip) => chip.getAttribute("data-kind"));
    expect(new Set(chips)).toEqual(new Set(["profile", "connector", "dataset", "execution", "page"]));
    expect(document.body.textContent).not.toMatch(/\bBroker\b|\bJS\b/);
  });
});

describe("the list", () => {
  it("shows Official for equitysi and Community for any other owner", async () => {
    view(fakeApi());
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
    view(fakeApi({ offers: offers({ local: false }) }));
    await screen.findByText("Yahoo chart");
    expect(screen.getByText("This page cannot change plugins")).toBeInTheDocument();
    expect(screen.getByText(NOT_LOCAL)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Version of/ })).toBeNull();
  });

  it("says why when git is missing, and offers no Install for a JS plugin", async () => {
    const base = offers();
    view(fakeApi({ offers: offers({ git: null, kinds: { ...base.kinds, js: { changes: "terminal", reason: "no_git", message: "x" } } }) }), "/plugins");
    await screen.findByText("Yahoo chart");
    expect(screen.getByText(/no git was found on this PC/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Install/ })).toBeNull();
    expect(screen.getByText("vth plugins install equitysi/yahoo-chart --version 1.1.0")).toBeInTheDocument();
  });

  it("shows the description of an entry as text, never as markup", async () => {
    view(fakeApi({ catalog: listing([item({ summary: "<script>alert(1)</script><b>bold</b>" })]) }));
    expect(await screen.findByText("<script>alert(1)</script><b>bold</b>")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
  });
});

describe("the review", () => {
  it("prepares an install of the latest, shows hosts, sends and commit, and applies only on its own button", async () => {
    const api = fakeApi();
    view(api);
    fireEvent.click(await screen.findByRole("button", { name: "Install Yahoo chart" }));
    const modal = await dialog();
    await within(modal).findByText("stream.example.com", { exact: false });
    expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "install", name: "equitysi/yahoo-chart", version: "1.1.0" }, expect.anything());
    expect(within(modal).getByText("The symbols you chart, to the stream.")).toBeInTheDocument();
    expect(within(modal).getByText(SHA)).toBeInTheDocument();
    expect(api.apply).not.toHaveBeenCalled();
    fireEvent.click(within(modal).getByRole("button", { name: "Install equitysi/yahoo-chart 1.1.0 (3f9a7c1)" }));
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
    view(api);
    await openVersion("Yahoo chart", "1.0.0");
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
    await openVersion("Yahoo chart", "1.0.0");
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
    fireEvent.click(await screen.findByRole("button", { name: "Update to 1.1.0 Yahoo chart" }));
    const modal = await dialog();
    const main = await within(modal).findByRole("button", { name: "Update equitysi/yahoo-chart to 1.1.0 (3f9a7c1)" });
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
    view(api);
    fireEvent.click(await screen.findByRole("button", { name: "Version of DNSE data" }));
    expect(screen.queryByRole("menuitem", { name: /^1\.0\.0/ })).toBeNull();
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: /Show yanked/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("show=yanked"));
    await openVersion(DNSE.title, "1.0.0");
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
    await within(plain).findByRole("button", { name: /^Install equitysi\/yahoo-chart/ });
    expect(within(plain).queryByText(label)).toBeNull();
  });

  it("shows the code banner and its box before code that runs", async () => {
    const api = fakeApi({ review: (request) => prepared(request, { runs_code: true }) });
    view(api, "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const modal = await dialog();
    const main = await within(modal).findByRole("button", { name: /^Install equitysi\/yahoo-chart/ });
    expect(within(modal).getByText("This runs code on this computer with your rights")).toBeInTheDocument();
    expect(main).toBeDisabled();
    fireEvent.click(within(modal).getByRole("checkbox", { name: /runs code on this computer with my rights/ }));
    expect(main).toBeEnabled();
  });

  it("removes only after its own button, and follows the job to its end", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const installed = item({ installed: true, current: "1.1.0" });
      const api = fakeApi({ catalog: listing([installed]) });
      view(api);
      fireEvent.click(await screen.findByRole("button", { name: "More for Yahoo chart" }));
      fireEvent.click(screen.getByRole("menuitem", { name: /^Remove/ }));
      const modal = await dialog();
      expect(api.prepare).toHaveBeenCalledWith({ kind: "js", action: "remove", name: "equitysi/yahoo-chart" }, expect.anything());
      fireEvent.click(await within(modal).findByRole("button", { name: "Remove equitysi/yahoo-chart" }));
      await waitFor(() => expect(api.apply).toHaveBeenCalledTimes(1));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_100);
      });
      expect(api.job).toHaveBeenCalledWith("job-1");
      expect(await within(modal).findByText("Removed equitysi/yahoo-chart")).toBeInTheDocument();
      expect(api.catalog.mock.calls.length).toBeGreaterThan(1);
      // Done closes the review, and the row needs no strip of a change the person watched end.
      fireEvent.click(within(modal).getByRole("button", { name: "Done" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(screen.queryByText("Removed equitysi/yahoo-chart")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says the review expired and reads it again, never applying the old one", async () => {
    const api = fakeApi();
    api.apply.mockRejectedValueOnce(refused("FORBIDDEN", "confirm_expired", "the confirmation expired"));
    view(api, "/plugins?change=install:equitysi/yahoo-chart@1.1.0");
    const modal = await dialog();
    fireEvent.click(await within(modal).findByRole("button", { name: /^Install equitysi/ }));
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
    fireEvent.click(await screen.findByRole("button", { name: "More for Yahoo chart" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Pin/ }));
    await waitFor(() => expect(api.pin).toHaveBeenCalledWith("equitysi/yahoo-chart", "1.1.0", "js"));
    expect(api.prepare).not.toHaveBeenCalled();
  });
});
