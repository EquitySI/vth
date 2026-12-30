import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { LOCALE_KEY } from "../src/lib/i18n";
import { LOOK_TABLES, version, show, pc, argvs, fail, noTable, ok, open, address, press, header, type Pc } from "./fixtures/strategyDetail";
import { detailAddress, detailPlaceOf } from "../src/screens/strategy-detail/address";
import { comparePair, endProblem, headerLine } from "../src/screens/strategy-detail/model";

// A strategy's detail (S-41, Spec 16 section 18.38) on a fake PC: `strategies show`, the four views and Compare from the
// address, `strategies diff`, Reproduce and Refit as one job each with a progress bar, the loading parts and "Updating".
// Switching an account's version opens the dialog (tests/switch-version.test.tsx); Start paper is in
// tests/strategy-paper.test.tsx, and the page itself sends no `strategies assign`.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));


beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// ------------------------------------------------------------------------------------------------- the detail

describe("the detail of a strategy", () => {
  it("reads `strategies show` for the newest version and its fit run, and draws the results view", async () => {
    open();
    await header();
    expect(argvs("strategies", "show")).toEqual([["strategies", "show", "crypto_core"]]);
    expect(screen.getByText(headerLine(version(3)))).toBeInTheDocument();
    await waitFor(() => expect(argvs("runs", "series")).toHaveLength(4));
    expect(argvs("runs", "show").map((argv) => argv[2])).toContain("r_fit00001");
    expect((await screen.findAllByText("Out of sample", { exact: false })).length).toBeGreaterThan(0);
    expect(await screen.findByText("Not looked at")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Results/ })).toHaveAttribute("aria-selected", "true");
  });

  it("draws the newest look of the version at its holdout, read from its look run", async () => {
    const looked = show(3, { version: version(3, { looks: [{ run: "r_look0001", by: "web:trader", at: "2026-12-10T08:00:00Z" }] }) });
    open("/research/strategies/crypto_core", { show: () => looked });
    await header();
    expect(await screen.findByRole("table", { name: "Metrics of the holdout beside the design period" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Look at the holdout" })).toBeNull();
    expect(argvs("runs", "show").map((argv) => argv[2])).toContain("r_look0001");
    expect(argvs("strategies", "holdout")).toHaveLength(0);
  });

  it("opens the version of the address", async () => {
    open("/research/strategies/crypto_core?version=2");
    await screen.findByRole("heading", { name: "crypto_core@2" });
    expect(argvs("strategies", "show")).toEqual([["strategies", "show", "crypto_core", "--version", "2"]]);
  });

  it("opens each of its four views from the address, and a tab changes the address", async () => {
    open("/research/strategies/crypto_core?view=members");
    await header();
    expect(await screen.findByRole("table", { name: "Members and candidates of crypto_core@3" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Members/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: /Versions/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=versions"));
    expect(await screen.findByRole("table", { name: "Versions of crypto_core, newest first" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Runs/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=runs"));
    // The accounts and paper sessions on any version, and the stages of this one with what each still lacks.
    expect(await screen.findByRole("table", { name: "Accounts on a version of crypto_core" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Paper sessions of crypto_core" })).toBeInTheDocument();
    expect(screen.getByText("Still lacks: 8 more days of paper (6 of 14)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Results/ }));
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core"));
  });

  it("opens Runs from the address with the accounts, their mode and version, and the buttons that open the switch dialog", async () => {
    open("/research/strategies/crypto_core?view=runs");
    await header();
    const accounts = await screen.findByRole("table", { name: "Accounts on a version of crypto_core" });
    expect(within(accounts).getByText("binance:main")).toBeInTheDocument();
    expect(within(accounts).getByText("Live")).toBeInTheDocument();
    expect(within(accounts).getByText("@2")).toBeInTheDocument();
    expect(within(accounts).getByRole("button", { name: /Switch to @3/ })).toBeInTheDocument();
    expect(within(accounts).getByRole("button", { name: /More changes of binance:main/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start paper with crypto_core@3" })).toBeInTheDocument();
  });

  it("says what is missing from a runs view in Vietnamese, from web/src/i18n/vi/strategies.ts", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    const empty = show(3, { accounts: [], paper: [], stages: [] });
    open("/research/strategies/crypto_core?view=runs", { show: () => empty });
    expect(await screen.findByText("Chưa tài khoản nào chạy phiên bản của crypto_core. Dùng Đổi cho tài khoản để gán.")).toBeInTheDocument();
    expect(screen.getByText("@3 chưa có giai đoạn nào. Giai đoạn Paper bắt đầu bằng Chạy Paper.")).toBeInTheDocument();
  });

  it("offers Start paper in an empty Paper sessions card, which opens its dialog", async () => {
    const empty = show(3, { accounts: [], paper: [], stages: [] });
    open("/research/strategies/crypto_core?view=runs", { show: () => empty });
    await header();
    expect(await screen.findByText("No paper session has run crypto_core.")).toBeInTheDocument();
    press("Start paper");
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("names the dataset of a version, and no venue", () => {
    expect(headerLine(version(3))).toContain(version(3).data.dataset);
    expect(headerLine(version(3))).not.toMatch(/binance spot|\(/);
  });

  it("Compare: names the other version in the address, reads `strategies diff` once, and draws the members that changed", async () => {
    open("/research/strategies/crypto_core?view=versions");
    await header();
    await screen.findByRole("table", { name: "Versions of crypto_core, newest first" });
    fireEvent.click(screen.getAllByRole("button", { name: /Compare/ })[0] as HTMLElement);
    await waitFor(() => expect(address()).toMatch(/^\/research\/strategies\/crypto_core\?view=versions&compare=\d$/));
    await waitFor(() => expect(argvs("strategies", "diff")).toHaveLength(1));
    const call = argvs("strategies", "diff")[0] ?? [];
    expect(call.slice(0, 2)).toEqual(["strategies", "diff"]);
    const other = Number(new URLSearchParams(address()?.split("?")[1]).get("compare"));
    expect(call.slice(2)).toEqual(comparePair("crypto_core", 3, other));
    expect(await screen.findByText("vol_target")).toBeInTheDocument();
    expect(screen.getByText("Added")).toBeInTheDocument();
    expect(screen.getByText("Reweighted")).toBeInTheDocument();
    press(/Close/);
    await waitFor(() => expect(address()).toBe("/research/strategies/crypto_core?view=versions"));
  });

  it("Compare: opens from `compare` in the address", async () => {
    open("/research/strategies/crypto_core?view=versions&compare=1");
    await header();
    await waitFor(() => expect(argvs("strategies", "diff")).toEqual([["strategies", "diff", "crypto_core@1", "crypto_core@3"]]));
    expect(await screen.findByText("crypto_core@1 compared with crypto_core@3")).toBeInTheDocument();
  });

  it("says Strategy not found, with a link to the list", async () => {
    open("/research/strategies/nope");
    expect(await screen.findByText("Strategy not found")).toBeInTheDocument();
    expect(screen.getByText("No strategy named 'nope'.")).toBeInTheDocument();
    press("All strategies");
    await waitFor(() => expect(address()).toBe("/research/strategies"));
  });
});

// -------------------------------------------------------------------------------- the chart of a holdout look

describe("the holdout result draws the equity of the look", () => {
  const TABLE = "Metrics of the holdout beside the design period";
  const looked = (over: Partial<Pc> = {}) => {
    const shown = show(3, { version: version(3, { looks: [{ run: "r_look0001", by: "web:trader", at: "2026-12-10T08:00:00Z" }] }) });
    open("/research/strategies/crypto_core", { show: () => shown, ...over });
  };
  const chart = () => screen.findByRole("img", { name: /^Holdout equity/ });
  const seriesOfLook = () => argvs("runs", "series").filter((argv) => argv[2] === "r_look0001");

  it("reads both series of the look's run and draws the two lines above the table, from the fit's start value", async () => {
    looked();
    const drawn = await chart();
    expect(seriesOfLook().map((argv) => argv[argv.indexOf("--what") + 1]).sort()).toEqual(["equal_weight", "equity"]);
    expect(drawn).toHaveAccessibleName("Holdout equity against equal weight: Holdout ends at 10,640.00; Equal weight ends at 10,310.00");
    const table = screen.getByRole("table", { name: TABLE });
    expect(drawn.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("Holdout equity")).toBeInTheDocument();
    expect((drawn.parentElement as HTMLElement).style.height).toBe("110px");
    // A point is read with the arrow keys, as on the other charts.
    expect(screen.getByRole("slider", { name: "Values of Holdout equity" })).toBeInTheDocument();
    // The chart reads two stored series: it asks for no other run and starts nothing.
    expect(argvs("strategies", "holdout")).toHaveLength(0);
  });

  it("draws the holdout line alone when the look has no equal-weight series", async () => {
    looked({ lookSeries: (what) => (what === "equity" ? ok(LOOK_TABLES.equity) : noTable(what)) });
    expect(await chart()).toHaveAccessibleName("Holdout equity: Holdout ends at 10,640.00");
    expect(screen.queryByText("This look has no equity series.")).toBeNull();
  });

  it("keeps the table and says so when the look has no equity series", async () => {
    looked({ lookSeries: noTable });
    expect(await screen.findByText("This look has no equity series.")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: TABLE })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /^Holdout equity/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("says the same of a stored series with no row", async () => {
    looked({ lookSeries: () => ok({ datetime: [], equity: [], drawdown: [] }) });
    expect(await screen.findByText("This look has no equity series.")).toBeInTheDocument();
  });

  it("draws a skeleton while the series load, with the table on the page", async () => {
    let release = (): void => undefined;
    const held = new Promise<void>((resolve) => (release = resolve));
    looked({ lookSeries: async (what) => held.then(() => ok(LOOK_TABLES[what])) });
    expect(await screen.findByRole("status", { name: "Loading the holdout equity" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: TABLE })).toBeInTheDocument();
    await act(async () => release());
    await chart();
    expect(screen.queryByRole("status", { name: "Loading the holdout equity" })).toBeNull();
  });

  it("shows the message of a failed read with Try again, keeps the table, and reads again", async () => {
    looked({ lookSeries: () => fail("STORE_ERROR", "The store is locked.") });
    expect(await screen.findByText("The holdout equity did not load")).toBeInTheDocument();
    expect(screen.getByText("The store is locked.")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: TABLE })).toBeInTheDocument();
    pc.lookSeries = undefined;
    press("Try again");
    await chart();
    expect(screen.queryByText("The store is locked.")).toBeNull();
  });

  it("asks for no series of a holdout before the look", async () => {
    open();
    await header();
    await waitFor(() => expect(argvs("runs", "series")).toHaveLength(4));
    expect(seriesOfLook()).toHaveLength(0);
  });

  it("names the chart and its missing series in Vietnamese", async () => {
    localStorage.setItem(LOCALE_KEY, "vi");
    looked({ lookSeries: noTable });
    expect(await screen.findByText("Lần xem này không có chuỗi equity.")).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------------------------- the two jobs

describe("Reproduce and Refit start one job each", () => {
  it("Reproduce: one `strategies reproduce NAME@V` for a double press, with a progress bar, and the view is read again after it", async () => {
    open("/research/strategies/crypto_core", { hold: true });
    await header();
    const reproduce = screen.getByRole("button", { name: /Reproduce/ });
    fireEvent.click(reproduce);
    fireEvent.click(reproduce);
    expect(await screen.findByRole("progressbar", { name: "Reproducing crypto_core@3" })).toBeInTheDocument();
    expect(await screen.findByText("Reproducing crypto_core@3, 40 %")).toBeInTheDocument();
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_reproduce:running");
    expect(argvs("strategies", "reproduce")).toEqual([["strategies", "reproduce", "crypto_core@3"]]);
    // Another press while it runs sends nothing.
    expect(screen.getByRole("button", { name: /Reproduce/ })).toBeDisabled();
    const reads = argvs("strategies", "show").length;
    await act(async () => pc.release?.());
    expect(await screen.findByText("crypto_core@3 reproduces")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar", { name: "Reproducing crypto_core@3" })).toBeNull();
    await waitFor(() => expect(argvs("strategies", "show").length).toBe(reads + 1));
    expect(argvs("strategies", "reproduce")).toHaveLength(1);
  });

  it("Reproduce that fails to match lists the differences and offers Refit on this engine", async () => {
    const failed = show(3, { reproduced: { run: "r_5b0e8d64", at: "2026-12-01T08:41:55Z", engine_version: "0.3.1", ok: false } });
    open("/research/strategies/crypto_core", { show: () => failed });
    expect(await screen.findByText("crypto_core@3 did not reproduce on engine 0.3.1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refit on this engine" })).toBeInTheDocument();
  });

  it("Refit: asks for the last day, refuses a wrong one, then starts one `strategies fit --from-version NAME@V --end DATE` and opens the builder's results", async () => {
    open("/research/strategies/crypto_core", { hold: true });
    await header();
    press(/^Refit/);
    const dialog = await screen.findByRole("dialog");
    const field = within(dialog).getByRole("textbox", { name: "Data up to" });
    expect(field).toHaveValue("2026-11-30");
    fireEvent.change(field, { target: { value: "30 Nov" } });
    press("Refit", dialog);
    expect(await within(dialog).findByText("Write the date as YYYY-MM-DD.")).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toHaveLength(0);
    fireEvent.change(field, { target: { value: "2026-09-30" } });
    const go = within(dialog).getByRole("button", { name: "Refit" });
    fireEvent.click(go);
    fireEvent.click(go);
    expect(await screen.findByRole("progressbar", { name: "Refitting crypto_core@3" })).toBeInTheDocument();
    expect(argvs("strategies", "fit")).toEqual([["strategies", "fit", "--from-version", "crypto_core@3", "--end", "2026-09-30"]]);
    expect(screen.getByTestId("jobs").textContent).toContain("strategy_refit:running");
    await act(async () => pc.release?.());
    await waitFor(() => expect(address()).toBe("/research/strategies/new?step=results&fit=r_refit001"));
    expect(argvs("strategies", "fit")).toHaveLength(1);
  });

  it("Refit: checks the day against the dataset", () => {
    expect(endProblem("2026-09-30", { start: "2021-01-01", end: "2026-11-30" })).toBeNull();
    expect(endProblem("2020-01-01", { start: "2021-01-01", end: "2026-11-30" })).toBe("The data begins on 2021-01-01: pick a later day.");
    expect(endProblem("2027-01-01", { start: "2021-01-01", end: "2026-11-30" })).toBe("The data ends on 2026-11-30: pick that day or an earlier one.");
    expect(endProblem("2026-02-31", { start: "2021-01-01", end: "2026-11-30" })).toBe("Write the date as YYYY-MM-DD.");
  });
});

// ---------------------------------------------------------------------------------------------------- loading

describe("loading and updating", () => {
  it("draws a strategy as a detail, figures and a chart, with their names, on the first read", async () => {
    let release = (): void => undefined;
    open("/research/strategies/crypto_core", { showGate: () => new Promise<void>((resolve) => (release = resolve)) });
    expect(await screen.findByRole("status", { name: "Loading crypto_core" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the results" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading the charts" })).toBeInTheDocument();
    release();
    await header();
    expect(screen.queryByRole("status", { name: "Loading crypto_core" })).toBeNull();
  });

  it("keeps the data on a second read and says Updating, then clears the mark", async () => {
    open("/research/strategies/crypto_core");
    await header();
    let release = (): void => undefined;
    pc.showGate = () => new Promise<void>((resolve) => (release = resolve));
    pc.hold = false;
    press(/Reproduce/);
    await waitFor(() => expect(screen.getByTestId("jobs").textContent).toContain("strategy_reproduce:succeeded"));
    // The job ended: the version is read again, holding the old data on the page.
    expect(await screen.findByText("Updating", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "crypto_core@3" })).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading crypto_core" })).toBeNull();
    pc.showGate = null;
    await act(async () => release());
    await waitFor(() => expect(screen.queryByText("Updating")).toBeNull());
  });
});

// ------------------------------------------------------------------------------------------------ no switching

describe("no switching of a version", () => {
  it("sends no `strategies assign`, `unassign`, `history` or `paper start` in any view, and offers Switch an account only once `connectors accounts` is read", async () => {
    for (const view of ["results", "members", "versions", "runs"]) {
      open(`/research/strategies/crypto_core?view=${view}`);
      await header();
      await screen.findByRole("tab", { name: /Results/ });
      await act(async () => void (await new Promise((resolve) => setTimeout(resolve, 20))));
      const sent = pc.calls.map((argv) => argv.slice(0, 2).join(" "));
      expect(sent.some((call) => /^strategies (assign|unassign|history)$/.test(call))).toBe(false);
      expect(pc.calls.some((argv) => argv[0] === "strategies" && argv[1] === "assign")).toBe(false);
      expect(sent).not.toContain("paper start");
      // The fake PC does not serve `connectors accounts`: no account is offered, so the menu is off.
      expect(screen.getByRole("button", { name: /Switch an account/ })).toBeDisabled();
      cleanup();
    }
  });
});

// -------------------------------------------------------------------------------------------- pure functions

describe("the address of the detail", () => {
  it("reads version, view and compare, and writes only what differs from the newest results view", () => {
    expect(detailPlaceOf(new URLSearchParams("version=2&view=versions&compare=1"))).toEqual({ version: 2, view: "versions", compare: 1, assign: null });
    expect(detailPlaceOf(new URLSearchParams("compare=1")).view).toBe("versions");
    expect(detailPlaceOf(new URLSearchParams("view=nowhere&version=0")).view).toBe("results");
    expect(detailAddress("crypto_core")).toBe("/research/strategies/crypto_core");
    expect(detailAddress("crypto_core", { version: 2, view: "versions", compare: 1 })).toBe("/research/strategies/crypto_core?version=2&view=versions&compare=1");
    expect(detailAddress("a b", { view: "runs" })).toBe("/research/strategies/a%20b?view=runs");
    expect(comparePair("x", 3, 1)).toEqual(["x@1", "x@3"]);
  });
});
