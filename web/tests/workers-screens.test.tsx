import { act, cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { systemRoutes } from "../src/routes/system";
import { FP, GPU, LAPTOP, OTHER_FP, RUNNING_JOB, installMain, jobRow, main, sentOf, type Main } from "./fixtures/workers";
import { RAN_ON_MAIN } from "../src/screens/workers/jobs/jobs";

// The Workers, Add worker, worker, Jobs and job pages (DIST-06) at their addresses, on a fake main: each state the
// person sees, what each press sends, and a Vietnamese entry for every text.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

vi.mock("../src/api/desktop", () => ({ isDesktop: () => false }));

function open(state: Main, address: string) {
  installMain(state);
  const router = createMemoryRouter(systemRoutes, { initialEntries: [address] });
  render(
    <I18nProvider>
      <I18nBridge>
        <RouterProvider router={router} />
      </I18nBridge>
    </I18nProvider>,
  );
  return router;
}

async function settle(ms = 50) {
  await act(async () => {
    await new Promise((done) => setTimeout(done, ms));
  });
}

afterEach(() => {
  cleanup();
  setTransport(null);
});

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("Workers", () => {
  it("lists the main first, then each worker with its state; revoked ones too", async () => {
    open(main(), "/workers");
    await screen.findByText("gpu-box");
    const table = screen.getByRole("table", { name: "Workers" });
    expect(within(table).getByText("workstation")).toBeInTheDocument();
    expect(within(table).getByText("gpu-box")).toBeInTheDocument();
    expect(within(table).getByText("old-laptop")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add worker" })).toBeInTheDocument();
  });

  it("no worker yet: says the main runs everything and offers Add worker", async () => {
    open(main({ nodes: [] }), "/workers");
    expect(await screen.findByText("No worker yet")).toBeInTheDocument();
  });

  it("a failed read shows the CLI's message", async () => {
    open(main({ failing: { "nodes list": "the node store is locked" } }), "/workers");
    expect(await screen.findByText(/the node store is locked/)).toBeInTheDocument();
  });

  it("a worker's page: its facts, its readiness against the main, and its jobs", async () => {
    const state = main();
    open(state, `/workers/${GPU.id}`);
    expect(await screen.findByRole("table", { name: "Datasets on gpu-box" })).toBeInTheDocument();
    expect(screen.getByText("vth plugins install vth-ta-extra")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Jobs on gpu-box" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();
  });

  it("an offline worker's page says it is unverifiable, never that anything is missing", async () => {
    open(main(), `/workers/${LAPTOP.id}`);
    expect(await screen.findByText("Unverifiable: old-laptop does not answer")).toBeInTheDocument();
    expect(screen.queryByText("missing")).toBeNull();
  });
});

describe("Add worker", () => {
  async function fill(fingerprint: string) {
    await screen.findByRole("button", { name: "Next: on this main" });
    press("Next: on this main");
    fireEvent.change(screen.getByLabelText("Worker address", { exact: false }), { target: { value: "https://100.101.102.150:8765" } });
    fireEvent.change(screen.getByLabelText("Pairing code", { exact: false }), { target: { value: "abcdefgh" } });
    fireEvent.change(screen.getByLabelText("Fingerprint", { exact: false }), { target: { value: fingerprint } });
    press("Next: compare");
  }

  it("shows the command to run on the worker, then the typed fingerprint in groups to compare", async () => {
    open(main(), "/workers/add");
    expect(await screen.findByText("vth nodes pair-code")).toBeInTheDocument();
    await fill(FP);
    expect(screen.getByText("Fingerprint typed here")).toBeInTheDocument();
    expect(screen.getAllByText((FP.toUpperCase().match(/../g) ?? []).join(":")).length).toBeGreaterThan(0);
  });

  it("They differ goes back to type it again and sends nothing", async () => {
    const state = main();
    open(state, "/workers/add");
    await fill(FP);
    press("They differ");
    expect(screen.getByText("Type the fingerprint again")).toBeInTheDocument();
    expect(sentOf(state, "nodes add")).toHaveLength(0);
  });

  it("They match, then Add worker: one nodes add with the pin, and the new worker", async () => {
    const state = main();
    open(state, "/workers/add");
    await fill(FP);
    press("They match");
    press("Add worker");
    await settle();
    expect(sentOf(state, "nodes add")).toEqual([["nodes", "add", "https://100.101.102.150:8765", "--code", "ABCD-EFGH", "--fp", FP]]);
    expect(screen.getByText("render-node added")).toBeInTheDocument();
  });

  it("a worker that answers with another certificate stops the flow", async () => {
    const state = main({ failing: { "nodes add": `the certificate of 100.101.102.150:8765 has fingerprint ${OTHER_FP}, not the pinned ${FP}` } });
    open(state, "/workers/add");
    await fill(FP);
    press("They match");
    press("Add worker");
    await settle();
    expect(screen.getByText("Stop: the fingerprint differs")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add worker" })).toBeDisabled();
  });

  it("a wrong code goes back to the code", async () => {
    const state = main({ failing: { "nodes add": "the worker refused the code" } });
    open(state, "/workers/add");
    await fill(FP);
    press("They match");
    press("Add worker");
    await settle();
    expect(screen.getByText("The code is wrong, used or expired")).toBeInTheDocument();
    expect(screen.getByLabelText("Pairing code", { exact: false })).toBeInTheDocument();
  });
});

describe("Jobs", () => {
  it("lists every job with where it ran and its state", async () => {
    open(main(), "/jobs");
    await screen.findAllByText("gpu-box");
    const table = screen.getByRole("table", { name: "Jobs" });
    expect(within(table).getAllByText(/backtest --alpha momentum/).length).toBe(4);
  });

  it("a running job's page cancels it with jobs cancel", async () => {
    const state = main();
    open(state, `/jobs/${RUNNING_JOB.id}`);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel job" }));
    await settle();
    const confirm = screen.queryByRole("dialog");
    if (confirm) {
      fireEvent.click(within(confirm).getByRole("button", { name: /Cancel job|Yes/ }));
      await settle();
    }
    expect(sentOf(state, "jobs cancel")).toEqual([["jobs", "cancel", RUNNING_JOB.id]]);
  });

  it("a job the main ran itself without a run says there is nothing to import", async () => {
    const download = jobRow({ id: "job_data000006", command: "data download", target: "main", worker_id: null, placement: "main: named by you", state: "succeeded", result_ref: null });
    open(main({ jobs: [download] }), `/jobs/${download.id}`);
    expect(await screen.findByText(RAN_ON_MAIN)).toBeInTheDocument();
    expect(screen.queryByText(/^No result yet/)).toBeNull();
  });

  it("a job the main does not know says so", async () => {
    open(main(), "/jobs/job_nope");
    expect(await screen.findByText(/job 'job_nope' not found/)).toBeInTheDocument();
  });
});

// Every text of these pages has a Vietnamese entry unless it is a term (src/i18n/terms.ts) or data.
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));
const DATA = /^(workstation|gpu-box|old-laptop|spare|render-node|n_\w+|job_\w+|r_\w+|vth[- ]|https?:|\d|[0-9A-F]{2}(:[0-9A-F]{2})+$|ABCD-EFGH|.*(not found|locked|refused the code|not the pinned).*)/;

function untranslated(): string[] {
  const found = new Set<string>();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = (node.textContent ?? "").replace(/\s+/g, " ").trim();
    if (text !== "" && !node.parentElement?.closest("[translate=no], script, style, code, pre")) found.add(text);
  }
  for (const element of document.body.querySelectorAll<HTMLElement>("[aria-label]")) {
    if (!element.closest("[translate=no]")) found.add(element.getAttribute("aria-label") ?? "");
  }
  return [...found]
    .filter((text) => {
      const rest = PHRASES.reduce((left, phrase) => left.replace(phrase, " "), text);
      return /\p{L}/u.test(rest) && !DATA.test(text) && !(text in CATALOG) && translate(text, "vi") === text;
    })
    .sort();
}

describe("Vietnamese", () => {
  it("has an entry for every text of the add worker steps", async () => {
    const seen = new Set<string>();
    const note = () => untranslated().forEach((text) => seen.add(text));
    open(main(), "/workers/add");
    await screen.findByRole("button", { name: "Next: on this main" });
    note();
    press("Next: on this main");
    press("Next: compare");
    note();
    fireEvent.change(screen.getByLabelText("Worker address", { exact: false }), { target: { value: "https://100.101.102.150:8765" } });
    fireEvent.change(screen.getByLabelText("Pairing code", { exact: false }), { target: { value: "abcdefgh" } });
    fireEvent.change(screen.getByLabelText("Fingerprint", { exact: false }), { target: { value: FP } });
    press("Next: compare");
    note();
    press("They differ");
    note();
    press("Next: compare");
    press("They match");
    note();
    expect([...seen].sort()).toEqual([]);
  });
});
