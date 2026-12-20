import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { orderValueProblem } from "../src/screens/strategy-detail/model";
import { paperArgv } from "../src/screens/strategy-detail/paper";
import { argvs, fail, header, open, show } from "./fixtures/strategyDetail";
import { missing, textsOf } from "./i18n-words";

// Start paper on a strategy's page (UX11-24): a dialog with the paper gates and the largest order, then one
// `paper start --strategy NAME@V --feed dataset:ID:follow --max-order-value N`, a simulated session run as a job. A gate
// that fails keeps the button off; a refusal of the command shows in the dialog.

vi.mock("../src/api/desktop", () => ({
  isDesktop: () => false,
  appStatus: vi.fn(async () => ({ pbt: null, home: "/tmp/vt-home", version: null })),
  appSetConfig: vi.fn(async () => undefined),
  pickFile: vi.fn(async () => null),
  pickFolder: vi.fn(async () => null),
}));

const REPRODUCED = { run: "r_5b0e8d64", at: "2026-12-12T08:00:00Z", engine_version: "0.3.1", ok: true };
/** Version 3, reproduced, with no paper session of its own. */
const READY = { ...show(3), paper: [], reproduced: REPRODUCED };

const paperCalls = () => argvs("paper", "start");
const startPaper = async () => {
  await header();
  fireEvent.click(screen.getByRole("button", { name: "Start paper with crypto_core@3" }));
  return screen.findByRole("dialog", { name: "Start paper: crypto_core@3" });
};

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  setTransport(null);
  vi.restoreAllMocks();
});

describe("Start paper", () => {
  it("says it is simulated, lists the gates and asks for the largest order before it sends anything", async () => {
    open("/research/strategies/crypto_core", { show: () => READY });
    const dialog = await startPaper();
    expect(within(dialog).getByText("Simulated")).toBeInTheDocument();
    expect(within(dialog).getByText("A paper session trades a simulated account: no order reaches a venue.")).toBeInTheDocument();
    expect(within(dialog).getByText("Reproducible")).toBeInTheDocument();
    expect(within(dialog).getByText("Limits")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Start paper" }));
    expect(await within(dialog).findByText("A paper session of a version needs a largest order.")).toBeInTheDocument();
    expect(paperCalls()).toHaveLength(0);
  });

  it("sends one `paper start --strategy NAME@V --max-order-value N` and says the session is starting", async () => {
    open("/research/strategies/crypto_core", { show: () => READY });
    const dialog = await startPaper();
    fireEvent.change(within(dialog).getByRole("textbox", { name: /Largest order/ }), { target: { value: "2000" } });
    const start = within(dialog).getByRole("button", { name: "Start paper" });
    fireEvent.click(start);
    fireEvent.click(start);
    await waitFor(() => expect(paperCalls()).toHaveLength(1));
    expect(paperCalls()[0]).toEqual(["paper", "start", "--strategy", "crypto_core@3", "--feed", `dataset:${READY.version.data.dataset}:follow`, "--max-order-value", "2000"]);
    expect(await screen.findByText("A paper session of crypto_core@3 is starting")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows a refusal of the command in the dialog and keeps it open", async () => {
    open("/research/strategies/crypto_core", { show: () => READY, paperRefusal: fail("STRATEGY_GATE", "A gate fails: reproducible.") });
    const dialog = await startPaper();
    fireEvent.change(within(dialog).getByRole("textbox", { name: /Largest order/ }), { target: { value: "500" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Start paper" }));
    expect(await within(dialog).findByText("The session did not start")).toBeInTheDocument();
    expect(within(dialog).getByText("A gate fails: reproducible.")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Start paper: crypto_core@3" })).toBeInTheDocument();
  });

  it("keeps the button off until the version reproduces, and offers Reproduce", async () => {
    open("/research/strategies/crypto_core", { show: () => ({ ...READY, reproduced: null }) });
    const dialog = await startPaper();
    expect(within(dialog).getAllByText("Not passed").length).toBeGreaterThan(0);
    expect(within(dialog).getByText("no reproduce of crypto_core@3 yet")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Start paper" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: /^Reproduce/ })).toBeInTheDocument();
  });

  it("keeps the button off while a session of the version runs", async () => {
    open("/research/strategies/crypto_core", { show: () => ({ ...READY, paper: [{ session: "p_7c3e91d2", version: 3, since: "2026-12-01T08:30:12Z", state: "running" as const }] }) });
    const dialog = await startPaper();
    expect(within(dialog).getByText("p_7c3e91d2 already runs crypto_core@3")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Start paper" })).toBeDisabled();
  });
});

/** Data the PC sent: names, ids, runs, versions, figures and the command's own words. The metrics and warnings of the
 * version are the results page's own, with their own tests. */
const DATA = /^(crypto_core.*|p_\w+|r_\w+|@\d+.*|mom_demo|rev_demo|binance_spot|0\.3\.1|[\d.,%+ x-]+|NaN|A gate fails: .*|\d+ notes?|\d+ fits on .*|No warnings\.)$/;

describe("the Vietnamese words", () => {
  it("covers the Start paper dialog, its refusal and the note", async () => {
    const seen: string[] = [];
    open("/research/strategies/crypto_core", { show: () => READY, paperRefusal: fail("STRATEGY_GATE", "A gate fails: reproducible.") });
    let dialog = await startPaper();
    fireEvent.click(within(dialog).getByRole("button", { name: "Start paper" }));
    await within(dialog).findByText("A paper session of a version needs a largest order.");
    fireEvent.change(within(dialog).getByRole("textbox", { name: /Largest order/ }), { target: { value: "500" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Start paper" }));
    await within(dialog).findByText("The session did not start");
    seen.push(...textsOf(dialog));
    cleanup();
    open("/research/strategies/crypto_core", { show: () => ({ ...READY, reproduced: null, paper: [{ session: "p_7c3e91d2", version: 3, since: "2026-12-01T08:30:12Z", state: "running" as const }] }) });
    dialog = await startPaper();
    seen.push(...textsOf(dialog));
    cleanup();
    open("/research/strategies/crypto_core", { show: () => READY });
    dialog = await startPaper();
    fireEvent.change(within(dialog).getByRole("textbox", { name: /Largest order/ }), { target: { value: "2000" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Start paper" }));
    const note = await screen.findByText("A paper session of crypto_core@3 is starting");
    seen.push(...textsOf(note.closest("[role=status], [role=alert], section, div") ?? document.body));
    expect(missing([...new Set(seen)].filter((text) => !DATA.test(text)))).toEqual([]);
  });
});

describe("the parts", () => {
  it("writes the command and checks the largest order", () => {
    expect(paperArgv("s@2", "majors_1d", " 150.5 ")).toEqual(["paper", "start", "--strategy", "s@2", "--feed", "dataset:majors_1d:follow", "--max-order-value", "150.5"]);
    expect(orderValueProblem("")).toBe("A paper session of a version needs a largest order.");
    expect(orderValueProblem("0")).toBe("Write a number above 0.");
    expect(orderValueProblem("-5")).toBe("Write a number above 0.");
    expect(orderValueProblem("12.5")).toBeNull();
  });
});
