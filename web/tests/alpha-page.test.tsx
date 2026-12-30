import { act, cleanup, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { address, callsOf, fail, flagsOf, ok, openPage, pc, runRow } from "./fixtures/alphaPage";

// The alpha page (`/research/alphas/:name`) on a fake PC: Results is the default tab, with the numbers and the three
// curves of the latest backtest and the runs of the alpha; Run starts `alphas setup NAME --run --mode one` and follows
// it, a refusal says why; the Code tab is always there, last (tests/studio.test.tsx covers what it holds).

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

// The machine the tests share is slow at times: a find waits longer than the default second.
vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

afterEach(() => {
  cleanup();
  setTransport(null);
});

/** The page is up: its tabs are drawn (the heading is drawn while it loads too). */
const ready = async () => {
  await screen.findByRole("tablist");
  return screen.getByRole("heading", { name: "setup_mom" });
};
const tabNames = () => within(screen.getByRole("tablist")).getAllByRole("tab").map((tab) => tab.textContent);

describe("the page and its tabs", () => {
  it("opens on Results, with Setup, Optimize and Code beside it", async () => {
    openPage();
    expect(await ready()).toBeInTheDocument();
    expect(tabNames()).toEqual(["Results", "Setup", "Optimize", "Code"]);
    expect(screen.getByRole("tab", { name: "Results" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Backtested")).toBeInTheDocument();
    expect(screen.getByText(/Last run r_latest00, .*, alphas\/setup_mom\.py/)).toBeInTheDocument();
  });

  it.each([
    ["a person", { kind: "person", id: "user", name: null }, "owner you"],
    ["a paired device of the person", { kind: "person", id: "device:phone1", name: null }, "owner you"],
    ["an agent", { kind: "agent", id: "quant", name: "Quant Lin" }, "owner agent Quant Lin"],
    ["a deleted agent", { kind: "agent", id: "quant", name: null }, "owner agent quant"],
  ])("the subtitle says who made the alpha: %s (RA-07)", async (_who, owner, text) => {
    openPage("/research/alphas/setup_mom", { shown: { owner } });
    await ready();
    expect(screen.getByText(new RegExp(`^Last run r_latest00, .*, alphas/setup_mom\\.py, ${text}$`))).toBeInTheDocument();
  });

  it.each([["null", { owner: null }], ["absent", {}]])("an alpha whose owner is not known (%s) keeps the subtitle as it was", async (_how, shown) => {
    openPage("/research/alphas/setup_mom", { shown });
    await ready();
    expect(screen.getByText(/^Last run r_latest00, .*, alphas\/setup_mom\.py$/)).toBeInTheDocument();
    expect(screen.queryByText(/owner/)).toBeNull();
  });

  it("writes the tab in the address without a new entry, and Results is the bare address", async () => {
    openPage();
    await screen.findByRole("tab", { name: "Setup" });
    fireEvent.click(screen.getByRole("tab", { name: "Setup" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?tab=setup"));
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom"));
  });

  it("Paper in the header opens the paper runs, in the period of the page", async () => {
    openPage("/research/alphas/setup_mom?period=30d");
    await ready();
    expect(screen.queryByRole("button", { name: "Optimize" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Paper" }));
    await waitFor(() => expect(address()).toBe("/research/runs?kind=paper&period=30d"));
  });

  it("the Code tab opens from the address and by a press", async () => {
    openPage("/research/alphas/setup_mom?tab=code");
    expect(await screen.findByRole("tab", { name: "Code" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("toolbar", { name: "Code actions" })).toBeInTheDocument();
    cleanup();
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("tab", { name: "Code" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?tab=code"));
  });

  it("an address the old Studio wrote opens the code on its check (`?panel=`), or Results (`?run=`)", async () => {
    openPage("/research/alphas/setup_mom?panel=validate");
    expect(await screen.findByRole("tab", { name: "Code" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("radio", { name: "Validate" })).toBeChecked();
    cleanup();
    openPage("/research/alphas/setup_mom?run=r_latest00");
    expect(await screen.findByRole("tab", { name: "Results" })).toHaveAttribute("aria-selected", "true");
  });

  it("says there is no such alpha, with the way back", async () => {
    openPage("/research/alphas/gone", { fails: { "alphas show": fail("ALPHA_NOT_FOUND", "no alpha named 'gone'") } });
    expect(await screen.findByText("There is no alpha named gone")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back to the library" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"));
  });

  it("says the alpha did not load on another error, and tries again", async () => {
    openPage("/research/alphas/setup_mom", { fails: { "alphas show": fail("STORE_ERROR", "the store is locked") } });
    expect(await screen.findByText("setup_mom did not load")).toBeInTheDocument();
    delete pc.fails["alphas show"];
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await ready()).toBeInTheDocument();
  });

  it("shows the loading parts while the alpha is read", async () => {
    let release = (): void => undefined;
    openPage("/research/alphas/setup_mom", { gates: { "alphas show": () => new Promise<void>((resolve) => (release = resolve)) } });
    expect(await screen.findByLabelText("Loading the chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Loading the runs")).toBeInTheDocument();
    await act(async () => release());
    expect(await ready()).toBeInTheDocument();
  });
});

describe("Results", () => {
  it("shows the numbers and the three curves of the latest backtest, read with `runs series --what returns`", async () => {
    openPage();
    expect(await screen.findByRole("group", { name: "Latest result of setup_mom" })).toBeInTheDocument();
    await screen.findByRole("img", { name: /Cumulative return from .* ends at \+18\.3\s%/ });
    expect(screen.getByRole("img", { name: /Drawdown at each day's close/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /one bar for each trading day in UTC/ })).toBeInTheDocument();
    expect(callsOf("runs series")).toEqual([["runs", "series", "r_latest00", "--what", "returns"]]);
    expect(screen.getByText(/Latest backtest: run r_latest00, 2024-01-01 to 2024-06-30, profile binance_spot, data sample_panel\./)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Open run r_latest00" })[0] as HTMLElement);
    await waitFor(() => expect(address()).toBe("/research/runs/r_latest00"));
  });

  it("lists the runs of the alpha with their parameters, newest first, and an optimization without numbers", async () => {
    openPage("/research/alphas/setup_mom?period=all", {
      runs: [runRow("r_latest00"), runRow("o_opt00000", { kind: "optimization", metrics: { objective: "sharpe_ratio" } }), runRow("r_older000", { request: { params: { window: 30 } } })],
    });
    const table = await screen.findByRole("table", { name: "Runs of setup_mom" });
    const opened = within(table).getAllByRole("button", { name: /^Open run / }).map((link) => link.getAttribute("aria-label"));
    expect(opened).toEqual(["Open run r_latest00", "Open run o_opt00000", "Open run r_older000"]);
    expect(within(table).getByText("window=30")).toBeInTheDocument();
    // The figures are the columns of every list of runs, each with what it means; there is no Profile column.
    const heads = within(table).getAllByRole("columnheader").map((cell) => cell.textContent ?? "");
    expect(heads.filter((head) => /^(Return|Sharpe|MDD)/.test(head))).toHaveLength(3);
    expect(heads.some((head) => head.startsWith("Profile"))).toBe(false);
    for (const head of within(table).getAllByRole("columnheader").filter((cell) => /^(Return|Sharpe|MDD)/.test(cell.textContent ?? ""))) {
      expect(head).toHaveAttribute("title");
    }
    expect(within(table).getByText("Optimization")).toBeInTheDocument();
  });

  it("an alpha that has not run says so, with Run and Open Setup", async () => {
    openPage("/research/alphas/setup_mom", { runs: [] });
    expect(await screen.findByText("This alpha has not run yet")).toBeInTheDocument();
    expect(screen.getByText("Not run")).toBeInTheDocument();
    expect(callsOf("runs series")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Open Setup" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?tab=setup"));
  });

  it("a failed newest backtest shows why, above the last one that succeeded", async () => {
    openPage("/research/alphas/setup_mom", { runs: [runRow("r_failed00", { state: "failed", error: "the panel has no close", metrics: null }), runRow("r_latest00")] });
    expect(await screen.findByText("The backtest failed (run r_failed00)")).toBeInTheDocument();
    expect(screen.getByText("the panel has no close")).toBeInTheDocument();
    expect(screen.getByText("Last run failed")).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: "Latest result of setup_mom" })).toBeInTheDocument();
  });

  it("says the curves did not load, and reads them again", async () => {
    openPage("/research/alphas/setup_mom", { returns: fail("STORE_ERROR", "run 'r_latest00' has no 'equity' table.") });
    expect(await screen.findByText("The curves did not load")).toBeInTheDocument();
    pc.returns = ok({ timezone: "UTC", currency: "USDT", initial_cash: 10000, days: 1, date: ["2024-01-02"], equity: [10100], return: [0.01] });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("The curves did not load")).toBeNull());
  });
});

describe("Run", () => {
  it("starts one backtest with the code's setup, shows its progress, then marks the new run", async () => {
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]).toEqual(["alphas", "setup", "setup_mom", "--mode", "one", "--run"]);
    await act(async () => pc.emit?.({ event: "progress", percent: 40, label: "bars" }));
    expect(await screen.findByRole("progressbar", { name: "Progress of the backtest of setup_mom" })).toBeInTheDocument();
    expect(screen.getByText("Running")).toBeInTheDocument();
    pc.runs = [runRow("r_new00000", { created: new Date().toISOString() }), runRow("r_latest00")];
    await act(async () => pc.finish?.(ok({ run: { runs: ["r_new00000"] } })));
    const table = await screen.findByRole("table", { name: "Runs of setup_mom" });
    await waitFor(() => expect(within(table).getByText("r_new00000")).toBeInTheDocument());
    expect(within(table).getByText("New")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar", { name: /Progress of the backtest/ })).toBeNull();
  });

  it("says why a refused run did not start, with the checks, and Open Setup", async () => {
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    const checks = [{ id: "dates", kind: "dates", severity: "refused", text: "The end is before the start." }];
    await act(async () => pc.finish?.(fail("CONFIG_ERROR", "The setup is refused.", { checks, trials: 1, needs_confirm: false })));
    expect(await screen.findByText("The backtest did not start")).toBeInTheDocument();
    expect(screen.getByText("The setup is refused.")).toBeInTheDocument();
    expect(screen.getByText("The end is before the start.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(screen.queryByText("The backtest did not start")).toBeNull());
  });

  it("opened by Run again (`?from=<id>`), Run repeats that backtest: dataset, days, profile and parameter values", async () => {
    const older = runRow("r_older000", { dataset: "btc_1d", profile: "bybit_spot", request: { alpha: "setup_mom", params: { window: 30, scale: 1.5 }, range: { from: "2023-01-01", to: "2023-12-31" } } });
    openPage("/research/alphas/setup_mom?from=r_older000", { runs: [runRow("r_latest00"), older] });
    await ready();
    expect(screen.getByText("Run repeats run r_older000: its dataset, its days, its profile and its parameter values.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]).toEqual([
      "alphas", "setup", "setup_mom", "--dataset", "btc_1d", "--param", "window=30", "--param", "scale=1.5",
      "--from", "2023-01-01", "--to", "2023-12-31", "--profile", "bybit_spot", "--mode", "one", "--run",
    ]);
  });

  it("a `?from=` that names no backtest of this alpha changes nothing", async () => {
    openPage("/research/alphas/setup_mom?from=o_opt00000", { runs: [runRow("r_latest00"), runRow("o_opt00000", { kind: "optimization" })] });
    await ready();
    expect(screen.queryByText(/^Run repeats run/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(pc.streamed[0]).toEqual(["alphas", "setup", "setup_mom", "--mode", "one", "--run"]);
  });

  it("an alpha with no data of its own runs on the dataset its newest run read; one with data sends none", async () => {
    openPage("/research/alphas/setup_mom", { shown: { data: null, universe: null }, runs: [runRow("r_latest00", { dataset: "btc_1d" })] });
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(flagsOf(pc.streamed[0], "--dataset")).toEqual(["btc_1d"]);
    cleanup();
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(pc.streamed).toHaveLength(1));
    expect(flagsOf(pc.streamed[0], "--dataset")).toEqual([]);
  });
});

const VERSIONS = [
  { source_hash: "96786eea6d99ed9c", first_saved: "2026-12-10T08:00:00Z", origin: "file" },
  { source_hash: "0a1b2c3d4e5f6a7b", first_saved: "2026-12-01T08:00:00Z", origin: "editor" },
];

describe("the header: Version, Duplicate, Archive and Copy id", () => {
  it("lists the stored sources in the Version menu, the one on disk checked, and opens an older one read only", async () => {
    openPage("/research/alphas/setup_mom", { versions: VERSIONS });
    await ready();
    expect(callsOf("alphas versions")).toEqual([["alphas", "versions", "setup_mom"]]);
    fireEvent.click(screen.getByRole("button", { name: /Version$/ }));
    const items = await screen.findAllByRole("menuitemcheckbox");
    expect(items.map((item) => item.getAttribute("aria-checked"))).toEqual(["true", "false"]);
    expect(items[0]).toHaveTextContent("v2");
    expect(items[1]).toHaveTextContent("v1");
    fireEvent.click(items[1] as HTMLElement);
    const box = await screen.findByRole("dialog", { name: "setup_mom v1" });
    expect(await within(box).findByText(/stored 0a1b2c3d4e5f6a7b/)).toBeInTheDocument();
    expect(callsOf("alphas source")).toContainEqual(["alphas", "source", "setup_mom", "--hash", "0a1b2c3d4e5f6a7b"]);
  });

  it("draws no Version menu when the store holds no source of the alpha", async () => {
    openPage();
    await ready();
    expect(screen.queryByRole("button", { name: /Version$/ })).toBeNull();
  });

  it("offers Duplicate, Archive and Copy id, and Copy id copies the name", async () => {
    const write = vi.fn(async () => undefined);
    Object.defineProperty(window.navigator, "clipboard", { value: { writeText: write }, configurable: true });
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "More about this alpha" }));
    const items = (await screen.findAllByRole("menuitem")).map((item) => item.textContent);
    expect(items).toEqual(["Duplicate", "Archive", "Copy id"]);
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy id" }));
    expect(write).toHaveBeenCalledWith("setup_mom");
  });

  it("Duplicate sends `alphas duplicate NAME --to NEW` and opens the copy", async () => {
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "More about this alpha" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Duplicate" }));
    const box = await screen.findByRole("dialog", { name: "Duplicate setup_mom" });
    const field = within(box).getByRole("textbox", { name: "New name" });
    expect(field).toHaveValue("setup_mom_copy");
    fireEvent.change(field, { target: { value: "Bad Name" } });
    expect(within(box).getByRole("button", { name: "Duplicate" })).toBeDisabled();
    fireEvent.change(field, { target: { value: "setup_mom_fast" } });
    fireEvent.click(within(box).getByRole("button", { name: "Duplicate" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom_fast"));
    expect(callsOf("alphas duplicate")).toEqual([["alphas", "duplicate", "setup_mom", "--to", "setup_mom_fast"]]);
  });

  it("says why a duplicate was refused and keeps the dialog open", async () => {
    openPage("/research/alphas/setup_mom", { fails: { "alphas duplicate": fail("CONFIG_ERROR", "an alpha named setup_mom_copy already exists.") } });
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "More about this alpha" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Duplicate" }));
    const box = await screen.findByRole("dialog", { name: "Duplicate setup_mom" });
    fireEvent.click(within(box).getByRole("button", { name: "Duplicate" }));
    expect(await within(box).findByText("an alpha named setup_mom_copy already exists.")).toBeInTheDocument();
    expect(address()).toBe("/research/alphas/setup_mom");
  });

  it("Archive asks first, sends `alphas archive NAME` and goes back to the library", async () => {
    openPage();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "More about this alpha" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Archive" }));
    const box = await screen.findByRole("dialog", { name: "Archive setup_mom?" });
    expect(callsOf("alphas archive")).toEqual([]);
    fireEvent.click(within(box).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "More about this alpha" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Archive" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Archive setup_mom?" })).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(address()).toBe("/research/alphas"));
    expect(callsOf("alphas archive")).toEqual([["alphas", "archive", "setup_mom"]]);
  });
});

describe("the period of the runs table", () => {
  const recent = () => new Date(Date.now() - 2 * 86_400_000).toISOString();
  const old = () => new Date(Date.now() - 20 * 86_400_000).toISOString();

  it("holds the runs of the last 7 days by default, and counts them against every run of the alpha", async () => {
    openPage("/research/alphas/setup_mom", { runs: [runRow("r_recent00", { created: recent() }), runRow("r_latest00", { created: old() })] });
    const table = await screen.findByRole("table", { name: "Runs of setup_mom" });
    expect(within(table).getByRole("button", { name: "Open run r_recent00" })).toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: "Open run r_latest00" })).toBeNull();
    expect(screen.getByText("1 of 2 runs, last 7 days, newest first")).toBeInTheDocument();
  });

  it("says a period holds no run of the alpha and widens it to the next range", async () => {
    openPage("/research/alphas/setup_mom", { runs: [runRow("r_latest00", { created: old() })] });
    expect(await screen.findByText("No runs in the last 7 days")).toBeInTheDocument();
    expect(screen.getByText("This alpha has 1 run in all. Widen the period to see more.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Widen the period" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?period=30d"));
    const table = await screen.findByRole("table", { name: "Runs of setup_mom" });
    expect(await within(table).findByRole("button", { name: "Open run r_latest00" })).toBeInTheDocument();
  });

  it("keeps the period of the address when the tab changes", async () => {
    openPage("/research/alphas/setup_mom?period=90d");
    await ready();
    fireEvent.click(screen.getByRole("tab", { name: "Setup" }));
    await waitFor(() => expect(address()).toBe("/research/alphas/setup_mom?tab=setup&period=90d"));
  });
});
