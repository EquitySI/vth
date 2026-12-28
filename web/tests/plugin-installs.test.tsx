import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CatalogItem, CatalogListing, ChangeJobState, ChangeOffers, ChangeRequest } from "../src/api/plugins";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { NOT_LOCAL } from "../src/screens/plugins/model";
import { listing, offers, pairable, prepared, refused, TIGHT, VN30 } from "../src/screens/plugins/testing";
import { INSTALL_POLL_MS, OFFERS_WAIT_MS, offlineTitle, OptimizerMethods, PluginInstalls, type PluginInstallApi, type PluginInstallsProps } from "../src/screens/shared/PluginInstalls";

// The install section of a place (UX11-19) against a fake change API: it reads the catalog of its kind and what this
// machine offers, pairs the page with the terminal's code, shows the confirm block from `prepare`, applies only from its
// button, follows the job (stage, percent, log), cancels it or says too late, and tells the page once it installed.

const now = () => "2026-12-19T09:00:00Z";

const HELD = { ...TIGHT, id: "kimnt93/held", name: "held", title: "Held profile", installed: true, current: "1.0.0" };

const PACKAGE: CatalogItem = {
  ...VN30,
  id: "kimnt93.ssi",
  name: "kimnt93.ssi",
  title: "SSI",
  kind: "connector",
  summary: "Vietnam stocks on SSI.",
  adds: "ssi",
  hosts: [],
  versions: [{ version: "1.0.0", yanked: false, folder: "connectors/kimnt93.ssi", commit: "abc", built_in: null, installed: false }],
};

const job = (over: Partial<ChangeJobState>): ChangeJobState => ({ state: "running", stage: "resolve", percent: 0, log: [], cancel: "open", result: null, error: null, ...over });

interface Fake {
  api: PluginInstallApi & { [K in keyof PluginInstallApi]: ReturnType<typeof vi.fn> };
  /** What the next look at the job answers. */
  next: ChangeJobState;
}

function fake(data: { catalog?: CatalogListing; offers?: ChangeOffers } = {}): Fake {
  const state: Fake = { next: job({}), api: undefined as never };
  state.api = {
    catalog: vi.fn(async (_kind: string) => data.catalog ?? listing([TIGHT, HELD])),
    offers: vi.fn(async () => data.offers ?? pairable()),
    askCode: vi.fn(async () => ({ expires_at: "2026-12-19T09:02:00Z" })),
    confirmCode: vi.fn(async (_code: string) => ({ paired: true, expires_at: "2026-12-19T09:15:00Z", can_pair: true })),
    prepare: vi.fn(async (request: ChangeRequest) => prepared(request, { kind: "profile", runs_code: false, manifest: { market_id: "vn_tight" } as never })),
    apply: vi.fn(async (_confirm: string) => ({ job_id: "job-7" })),
    job: vi.fn(async (_id: string) => state.next),
    cancel: vi.fn(async (_id: string) => ({ ...state.next, cancel: "requested" as const })),
  } as Fake["api"];
  return state;
}

const flush = () =>
  act(async () => {
    for (let i = 0; i < 20; i++) await Promise.resolve();
  });

function draw(server: Fake, extra: Partial<PluginInstallsProps> = {}) {
  return render(
    <I18nProvider>
      <I18nBridge>
        <PluginInstalls api={server.api} kind="profile" now={now} title="Profile plugins" subtitle="A profile plugin adds a profile to the list above, ready for a backtest." {...extra} />
      </I18nBridge>
    </I18nProvider>,
  );
}

const rowOf = (title: string) => screen.getByText(title, { selector: "span" }).closest("li")!;

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("the install section", () => {
  it("reads the catalog of its kind and lists what is installed first, and changes nothing on load", async () => {
    const server = fake();
    draw(server);
    await flush();
    expect(server.api.catalog).toHaveBeenCalledWith("profile", expect.anything());
    const rows = within(screen.getByRole("region", { name: "Profile plugins" })).getAllByRole("listitem");
    expect(rows.map((row) => row.querySelector("span span")?.textContent)).toEqual(["Held profile", "VN tight"]);
    expect(screen.getByText("1 installed, 1 to install")).toBeInTheDocument();
    expect(server.api.prepare).not.toHaveBeenCalled();
    expect(server.api.apply).not.toHaveBeenCalled();
  });

  it("names a row by its title, the shown name and the mark", async () => {
    draw(fake({ catalog: listing([TIGHT, { ...HELD, id: "equitysi/held", tier: "official" }]) }));
    await flush();
    const name = (title: string) => rowOf(title).querySelector("[translate=no][dir=ltr]")?.textContent;
    expect(name("Held profile")).toBe("held");
    expect(within(rowOf("Held profile")).getByText("Official - EquitySI")).toBeInTheDocument();
    expect(name("VN tight")).toBe("kimnt93/vn-tight");
    expect(within(rowOf("VN tight")).getByText("Community")).toBeInTheDocument();
  });

  it("pairs the page, confirms, follows the percent and the log, says too late to a cancel, and reloads the place", async () => {
    const server = fake();
    const onInstalled = vi.fn();
    draw(server, { onInstalled, doneNote: (item) => `${item.title} is listed with the profiles.` });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    // The page is not paired: the terminal prints a code, and nothing was prepared yet.
    expect(server.api.askCode).toHaveBeenCalledTimes(1);
    expect(server.api.prepare).not.toHaveBeenCalled();
    const row = rowOf("VN tight");
    fireEvent.change(within(row).getByRole("textbox", { name: "Pairing code" }), { target: { value: "k7p2-qx9z" } });
    fireEvent.click(within(row).getByRole("button", { name: "Pair" }));
    await flush();
    expect(server.api.confirmCode).toHaveBeenCalledWith("K7P2QX9Z");
    expect(server.api.prepare).toHaveBeenCalledWith({ kind: "profile", action: "install", name: TIGHT.id, version: "1.0.0" });
    expect(within(row).getByRole("heading", { name: "Confirm the install of VN tight 1.0.0" })).toBeInTheDocument();
    expect(within(row).getByText("Paired")).toBeInTheDocument();
    expect(server.api.apply).not.toHaveBeenCalled();
    server.next = job({ stage: "stage", percent: 35, log: ["resolve: kimnt93/vn-tight 1.0.0", "stage: copying the profile"] });
    fireEvent.click(within(row).getByRole("button", { name: "Confirm and install" }));
    await flush();
    expect(server.api.apply).toHaveBeenCalledWith("confirm-1");
    expect(within(row).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "35");
    expect(within(within(row).getByRole("log")).getByText("stage: copying the profile")).toBeInTheDocument();
    // It moves on: the page looks once a second.
    server.next = job({ stage: "install", percent: 70, log: ["install: writing the profile"], cancel: "closed" });
    await act(async () => vi.advanceTimersByTimeAsync(INSTALL_POLL_MS));
    await flush();
    expect(within(row).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "70");
    server.api.cancel.mockRejectedValueOnce(refused("BUSY", "too_late", "the change is installing; it can no longer be cancelled"));
    fireEvent.click(within(row).getByRole("button", { name: "Cancel VN tight" }));
    await flush();
    expect(server.api.cancel).toHaveBeenCalledWith("job-7");
    expect(within(row).getByText("Too late to cancel: it is installing")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Cancel VN tight" })).toBeDisabled();
    server.next = job({ state: "succeeded", stage: "verify", percent: 100, log: ["verify: vn_tight"], cancel: "closed", result: { status: "changed" } });
    const reads = server.api.catalog.mock.calls.length;
    await act(async () => vi.advanceTimersByTimeAsync(INSTALL_POLL_MS));
    await flush();
    expect(within(row).getByText("VN tight is listed with the profiles.")).toBeInTheDocument();
    expect(onInstalled).toHaveBeenCalledWith(expect.objectContaining({ id: TIGHT.id }));
    expect(server.api.catalog.mock.calls.length).toBeGreaterThan(reads);
    // The job ended: nobody looks at it any more.
    const looks = server.api.job.mock.calls.length;
    await act(async () => vi.advanceTimersByTimeAsync(INSTALL_POLL_MS * 3));
    expect(server.api.job.mock.calls.length).toBe(looks);
  });

  it("stops a job that a cancel reached before it installed: nothing was installed", async () => {
    const server = fake({ offers: pairable({ ui_session: { paired: true, expires_at: "2026-12-19T09:15:00Z", can_pair: true } }) });
    draw(server);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    // Paired already: straight to the confirm block.
    expect(server.api.askCode).not.toHaveBeenCalled();
    server.next = job({ stage: "inspect", percent: 10 });
    fireEvent.click(screen.getByRole("button", { name: "Confirm and install" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Cancel VN tight" }));
    await flush();
    expect(screen.getByRole("button", { name: /Cancelling/ })).toBeInTheDocument();
    server.next = job({ state: "cancelled", stage: "inspect", percent: 10, cancel: "closed", error: "the change was cancelled; nothing was installed" });
    await act(async () => vi.advanceTimersByTimeAsync(INSTALL_POLL_MS));
    await flush();
    expect(screen.getByRole("heading", { name: "The install of VN tight 1.0.0 was cancelled" })).toBeInTheDocument();
    expect(screen.getByText("Nothing was installed: this PC is as it was.")).toBeInTheDocument();
  });

  it("fails with the error in the log and Retry, and says which restart a package waits for", async () => {
    const server = fake({ offers: offers({ kinds: { ...offers().kinds, profile: { changes: "click", reason: null, message: null } } }) });
    draw(server);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    server.next = job({ state: "failed", stage: "check", percent: 50, log: ["check: loading"], error: "the profile does not load" });
    fireEvent.click(screen.getByRole("button", { name: "Confirm and install" }));
    await flush();
    expect(screen.getAllByText("the profile does not load").length).toBeGreaterThan(0);
    fireEvent.click(screen.getAllByRole("button", { name: "Retry VN tight" })[0]!);
    await flush();
    expect(server.api.prepare).toHaveBeenCalledTimes(2);
    cleanup();
    const restart = fake({ catalog: listing([{ ...PACKAGE, installed: true, current: "1.0.0", restart_pending: true }]), offers: offers() });
    draw(restart, { kind: "connector", title: "Connector plugins" });
    await flush();
    expect(screen.getByText("Installed, restart needed")).toBeInTheDocument();
    expect(screen.getByText("Restart vth serve to load it.")).toBeInTheDocument();
  });

  it("counts the wrong codes, and asks for a new one once the code is void", async () => {
    const server = fake();
    draw(server);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    server.api.confirmCode.mockRejectedValueOnce(refused("FORBIDDEN", "code_wrong", "the code is wrong"));
    fireEvent.change(screen.getByRole("textbox", { name: "Pairing code" }), { target: { value: "AAAAAAAA" } });
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await flush();
    expect(screen.getByText("That code is not right. Tries left: 4.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Pairing code" })).toHaveValue("");
    server.api.confirmCode.mockRejectedValueOnce(refused("FORBIDDEN", "code_void", "the code is void"));
    fireEvent.change(screen.getByRole("textbox", { name: "Pairing code" }), { target: { value: "BBBBBBBB" } });
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await flush();
    expect(screen.getByText("Too many wrong codes")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ask for a new code" }));
    await flush();
    expect(server.api.askCode).toHaveBeenCalledTimes(2);
    expect(server.api.prepare).not.toHaveBeenCalled();
  });

  it("shows the command to run at the PC on a page that cannot install, and calls nothing", async () => {
    const server = fake({ offers: offers({ local: false }) });
    draw(server);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    expect(screen.getByRole("heading", { name: "Install at the PC's terminal" })).toBeInTheDocument();
    expect(screen.getByText("vth plugins install kimnt93/vn-tight --version 1.0.0")).toBeInTheDocument();
    expect(server.api.askCode).not.toHaveBeenCalled();
    expect(server.api.prepare).not.toHaveBeenCalled();
    cleanup();
    // A server that cannot show a code: the same command, with why.
    const terminal = fake();
    terminal.api.askCode.mockRejectedValueOnce(refused("UNAVAILABLE", "no_terminal", "no terminal"));
    draw(terminal);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    expect(screen.getByRole("heading", { name: "Install at the PC's terminal" })).toBeInTheDocument();
  });

  it("pairs again when prepare finds the pairing ended", async () => {
    const server = fake({ offers: pairable({ ui_session: { paired: true, expires_at: "2026-12-19T09:15:00Z", can_pair: true } }) });
    server.api.prepare.mockRejectedValueOnce(refused("FORBIDDEN", "not_ui_session", "pair this page"));
    draw(server);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    expect(screen.getByRole("heading", { name: "Pair this page first" })).toBeInTheDocument();
    expect(server.api.askCode).toHaveBeenCalledTimes(1);
  });

  it("starts the install the address asks for (?install=<venue>) once, by what it adds", async () => {
    const server = fake({ catalog: listing([PACKAGE]), offers: offers({ kinds: { ...offers().kinds, python: { changes: "click", reason: null, message: null } } }) });
    const onStarted = vi.fn();
    draw(server, { kind: "connector", title: "Connector plugins", start: "ssi", onStarted });
    await flush();
    expect(server.api.prepare).toHaveBeenCalledWith({ kind: "python", action: "install", name: "kimnt93.ssi", version: "1.0.0" });
    expect(onStarted).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("heading", { name: "Confirm the install of SSI 1.0.0" })).toBeInTheDocument();
  });

  it("says when the catalog is the last copy, and offers Try again when it could not be read", async () => {
    const offline = fake({ catalog: { ...listing([TIGHT]), reason: "as of 2026-12-19 08:00, offline" } });
    draw(offline);
    await flush();
    expect(screen.getByText("As of 2026-12-19 08:00, offline")).toBeInTheDocument();
    expect(screen.getByText("The catalog could not be read just now. This is the last copy kept on this PC.")).toBeInTheDocument();
    cleanup();
    const failing = fake();
    failing.api.catalog.mockRejectedValueOnce(refused("UNAVAILABLE", "catalog_unavailable", "the catalog is unavailable"));
    draw(failing);
    await flush();
    expect(screen.getByText("The plugin catalog could not be read")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await flush();
    expect(screen.getByRole("button", { name: "Install VN tight" })).toBeInTheDocument();
  });

  it("names what must restart: the desktop app where vth runs inside it, else vth serve", async () => {
    const waiting = { ...HELD, restart_pending: true };
    for (const [mode, words] of [["pip_wheel", "Restart vth serve to load it."], ["frozen_sidecar", "Restart the desktop app to load it."]] as const) {
      draw(fake({ catalog: listing([waiting]), offers: pairable({ install_mode: mode }) }));
      await flush();
      expect(within(rowOf("Held profile")).getByText(words)).toBeInTheDocument();
      cleanup();
    }
    expect(offlineTitle("as of 2026-12-19T08:00:00Z, offline")).toBe("As of 2026-12-19 08:00, offline");
    expect(offlineTitle("the catalog is broken")).toBe("the catalog is broken");
  });

  it("lists only what the place asks for, and keeps a row whose install is open", async () => {
    const server = fake({ catalog: listing([PACKAGE, { ...PACKAGE, id: "kimnt93.other", title: "Other", adds: null }]), offers: offers({ local: false }) });
    draw(server, { kind: "connector", title: "Connectors to install", only: (item) => (item.adds ?? null) !== null && !item.installed });
    await flush();
    expect(screen.queryByText("Other")).toBeNull();
    expect(screen.getByText("SSI")).toBeInTheDocument();
  });
});

// CI-06: the rows show as soon as the catalog is read, which can be before the page knows what this PC offers.
describe("a press before the offers are read", () => {
  /** A server whose offers answer only when the test says so, once per read. */
  function late() {
    const server = fake();
    const reads: { answer: (data: ChangeOffers) => void; fail: (error: unknown) => void }[] = [];
    server.api.offers = vi.fn(() => new Promise<ChangeOffers>((answer, fail) => reads.push({ answer, fail })));
    return { server, reads };
  }
  const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

  it("is kept: the row says it is working, and the install goes on when the offers arrive", async () => {
    const { server, reads } = late();
    draw(server);
    await flush();
    press("Install VN tight");
    await flush();
    expect(screen.getByRole("button", { name: /^Preparing/ })).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("heading", { name: "Install at the PC's terminal" })).toBeNull();
    expect(server.api.askCode).not.toHaveBeenCalled();
    reads[0]!.answer(pairable());
    await flush();
    expect(screen.getByRole("heading", { name: "Pair this page first" })).toBeInTheDocument();
    expect(server.api.askCode).toHaveBeenCalledTimes(1);
    expect(server.api.prepare).not.toHaveBeenCalled();
  });

  it("starts one install, also when it is pressed twice", async () => {
    const { server, reads } = late();
    draw(server);
    await flush();
    const button = screen.getByRole("button", { name: "Install VN tight" });
    act(() => {
      button.click();
      button.click();
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /^Preparing/ }));
    reads[0]!.answer(pairable({ ui_session: { paired: true, expires_at: "2026-12-19T09:15:00Z", can_pair: true } }));
    await flush();
    expect(screen.getByRole("heading", { name: "Confirm the install of VN tight 1.0.0" })).toBeInTheDocument();
    expect(server.api.prepare).toHaveBeenCalledTimes(1);
    expect(server.api.askCode).not.toHaveBeenCalled();
  });

  it("shows the error when the offers cannot be read, and Install and Retry read them again", async () => {
    const { server, reads } = late();
    draw(server);
    await flush();
    press("Install VN tight");
    await flush();
    reads[0]!.fail(refused("UNAVAILABLE", "offers_unavailable", "the offers are unavailable"));
    await flush();
    expect(screen.getByRole("heading", { name: "The install of VN tight did not start" })).toBeInTheDocument();
    expect(screen.getByText("the offers are unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Install at the PC's terminal" })).toBeNull();
    press("Install VN tight");
    await flush();
    expect(server.api.offers).toHaveBeenCalledTimes(2);
    reads[1]!.fail(refused("UNAVAILABLE", "offers_unavailable", "still unavailable"));
    await flush();
    expect(screen.getByText("still unavailable")).toBeInTheDocument();
    press("Retry VN tight");
    await flush();
    expect(server.api.offers).toHaveBeenCalledTimes(3);
    expect(server.api.prepare).not.toHaveBeenCalled();
    reads[2]!.answer(pairable());
    await flush();
    expect(screen.getByRole("heading", { name: "Pair this page first" })).toBeInTheDocument();
    expect(server.api.askCode).toHaveBeenCalledTimes(1);
  });

  it("does not wait for ever for offers that never answer", async () => {
    const { server, reads } = late();
    draw(server);
    await flush();
    press("Install VN tight");
    await act(async () => vi.advanceTimersByTimeAsync(OFFERS_WAIT_MS));
    await flush();
    expect(screen.getByRole("heading", { name: "The install of VN tight did not start" })).toBeInTheDocument();
    expect(screen.getByText("Cannot reach the PC.")).toBeInTheDocument();
    // The offers are read afresh. The press was dropped: their answer starts nothing until the next press.
    expect(server.api.offers).toHaveBeenCalledTimes(2);
    reads[1]!.answer(pairable());
    await flush();
    expect(server.api.askCode).not.toHaveBeenCalled();
    press("Install VN tight");
    await flush();
    expect(server.api.askCode).toHaveBeenCalledTimes(1);
  });

  it("is dropped when the page is left while it waits", async () => {
    const { server, reads } = late();
    const page = draw(server);
    await flush();
    press("Install VN tight");
    await flush();
    page.unmount();
    reads[0]!.answer(pairable());
    await act(async () => vi.advanceTimersByTimeAsync(OFFERS_WAIT_MS));
    await flush();
    expect(server.api.askCode).not.toHaveBeenCalled();
    expect(server.api.prepare).not.toHaveBeenCalled();
    expect(server.api.offers).toHaveBeenCalledTimes(1);
  });

  it("is still refused on a page that is on another machine", async () => {
    const { server, reads } = late();
    draw(server);
    await flush();
    press("Install VN tight");
    await flush();
    reads[0]!.answer(offers({ local: false }));
    await flush();
    expect(screen.getByRole("heading", { name: "Install at the PC's terminal" })).toBeInTheDocument();
    expect(screen.getByText(NOT_LOCAL)).toBeInTheDocument();
    expect(server.api.askCode).not.toHaveBeenCalled();
    expect(server.api.prepare).not.toHaveBeenCalled();
  });
});

describe("Optimize", () => {
  it("lists the built-in methods as installed, and two examples of optimizer plugins with Install off", () => {
    render(<OptimizerMethods />);
    const section = screen.getByRole("region", { name: "Optimizer methods" });
    expect(within(section).getByText("Grid search")).toBeInTheDocument();
    expect(within(section).getByText("Walk-forward")).toBeInTheDocument();
    expect(within(section).getAllByText("Installed")).toHaveLength(2);
    const installs = within(section).getAllByRole("button", { name: /^Install/ });
    expect(installs.map((button) => button.getAttribute("aria-label"))).toEqual(["Install Bayesian search", "Install Genetic search"]);
    for (const button of installs) expect(button).toBeDisabled();
    expect(within(section).getAllByText("Example")).toHaveLength(2);
    expect(within(section).getAllByText("There is no optimizer plugin kind yet: this row is an example of what the catalog will offer.")).toHaveLength(2);
  });
});

// ---- every word in Vietnamese ----

const NAMED = ["aria-label", "title", "placeholder", "aria-valuetext"];

function textsOf(root: ParentNode): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style")) found.add(text);
  }
  for (const element of root.querySelectorAll<HTMLElement>("*")) {
    if (element.closest("[translate=no]")) continue;
    for (const name of NAMED) {
      const value = element.getAttribute(name)?.trim();
      if (value) found.add(value);
    }
  }
  return [...found];
}

/** Data the server or the catalog wrote (titles, ids, versions, messages) stays as it is. */
const DATA = new Set(["VN tight", "Held profile", "kimnt93", "vn-tight", "held", "HOSE with a tight price band.", "1.0.0", "the profile does not load", "the code is wrong"]);
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length);

function missing(texts: readonly string[]): string[] {
  const exempt = (text: string) => {
    const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
    return !/\p{L}/u.test(rest) || text in CATALOG || DATA.has(text) || /^\d/.test(text);
  };
  return texts.filter((text) => !exempt(text) && translate(text, "vi") === text).sort();
}

describe("words", () => {
  it("every text of the section, in every state of a row, has a Vietnamese entry", async () => {
    const found = new Set<string>();
    const collect = () => {
      for (const text of missing(textsOf(document.body))) found.add(text);
    };
    const server = fake();
    draw(server, { doneNote: (item) => `${item.title} is listed with the profiles.` });
    await flush();
    collect();
    fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
    await flush();
    collect();
    server.api.confirmCode.mockRejectedValueOnce(refused("FORBIDDEN", "code_wrong", "the code is wrong"));
    fireEvent.change(screen.getByRole("textbox", { name: "Pairing code" }), { target: { value: "AAAAAAAA" } });
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await flush();
    collect();
    fireEvent.change(screen.getByRole("textbox", { name: "Pairing code" }), { target: { value: "AAAAAAAA" } });
    fireEvent.click(screen.getByRole("button", { name: "Pair" }));
    await flush();
    collect();
    server.next = job({ stage: "stage", percent: 35, log: ["stage: x"] });
    fireEvent.click(screen.getByRole("button", { name: "Confirm and install" }));
    await flush();
    collect();
    server.api.cancel.mockRejectedValueOnce(refused("BUSY", "too_late", "too late"));
    fireEvent.click(screen.getByRole("button", { name: "Cancel VN tight" }));
    await flush();
    collect();
    server.next = job({ state: "succeeded", stage: "verify", percent: 100, result: { restart_required: true } });
    await act(async () => vi.advanceTimersByTimeAsync(INSTALL_POLL_MS));
    await flush();
    collect();
    cleanup();
    for (const offer of [offers({ local: false }), pairable()]) {
      const other = fake({ offers: offer, catalog: { ...listing([TIGHT]), reason: "as of 2026-12-19 08:00, offline" } });
      other.api.confirmCode.mockRejectedValueOnce(refused("FORBIDDEN", "code_expired", "the code expired"));
      draw(other);
      await flush();
      fireEvent.click(screen.getByRole("button", { name: "Install VN tight" }));
      await flush();
      collect();
      if (offer.local) {
        fireEvent.change(screen.getByRole("textbox", { name: "Pairing code" }), { target: { value: "AAAAAAAA" } });
        fireEvent.click(screen.getByRole("button", { name: "Pair" }));
        await flush();
        expect(screen.getByText("The code expired")).toBeInTheDocument();
        collect();
      }
      cleanup();
    }
    render(
      <I18nProvider>
        <OptimizerMethods />
      </I18nProvider>,
    );
    collect();
    expect([...found].sort()).toEqual([]);
  }, 30_000);
});
