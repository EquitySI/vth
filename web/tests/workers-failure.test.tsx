import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { ScreenState } from "../src/design/contract/common";
import { setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { systemRoutes } from "../src/routes/system";
import { RECONNECT_MS, linkBanner, linkDown, linkOf } from "../src/screens/workers/mainLink";
import { GPU, GPU_REPORT, LAPTOP, NO_FACTS, NOW, installMain, jobRow, main, sentOf, type Main } from "./fixtures/workers";

// The failure states of the workers and jobs pages (DIST-08, UX-10 W4) on a fake main: a worker that stops answering,
// a stop it does not confirm, a result waiting in its spool or failing its hash check, a version it refuses, and a
// main that does not answer the page. Offline is never shown as stopped. Every text has a Vietnamese entry.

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

afterEach(() => {
  cleanup();
  setTransport(null);
});

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const at = (seconds: number) => new Date(NOW.getTime() - seconds * 1000).toISOString();

/** A job on old-laptop, which stopped answering 40 s ago after 3 missed heartbeats. */
const SILENT_JOB = jobRow({
  id: "job_silent00001",
  target: LAPTOP.id,
  worker_id: LAPTOP.id,
  health: "unverifiable",
  heartbeat: at(40),
  dispatch: { ...NO_FACTS, unverifiable_since: at(40), missed: 3 },
});
/** A job on old-laptop whose cancel it did not confirm. */
const UNCONFIRMED_JOB = jobRow({
  id: "job_unconf00002",
  target: LAPTOP.id,
  worker_id: LAPTOP.id,
  cancel_requested: true,
  dispatch: { ...NO_FACTS, stop: "stop_unknown", stop_at: at(20) },
});
/** A job on gpu-box that finished while the main was away: its result waits in the spool. */
const WAITING_JOB = jobRow({
  id: "job_wait000003",
  dispatch: { ...NO_FACTS, result_state: "waiting", spooled: { finished_at: at(300), bytes: 48_000 } },
});
/** A job on gpu-box whose result failed its hash check. */
const IMPORT_FAILED_JOB = jobRow({
  id: "job_hash000004",
  state: "failed",
  finished: at(60),
  error: { code: "IMPORT_FAILED", message: "the result's hash does not match what the worker announced" },
  dispatch: { ...NO_FACTS, result_state: "import_failed", import_failure: { expected: "a".repeat(64), got: "b".repeat(64), bytes: 48_000, at: at(60) } },
});

function failing(partial: Partial<Main> = {}): Main {
  return main({ jobs: [SILENT_JOB, UNCONFIRMED_JOB, WAITING_JOB, IMPORT_FAILED_JOB], silent: [LAPTOP.id], ...partial });
}

describe("the link to the main", () => {
  const network: ScreenState<unknown> = { status: "error", data: null, error: { code: "NETWORK", message: "Failed to fetch", problems: [], retryable: true, command: null }, stale: false, fetched_at: null, slow: false };

  it("a read that never reached the main is a lost link; a refusal is not", () => {
    expect(linkDown(network)).toBe(true);
    expect(linkDown({ ...network, error: { ...network.error!, code: "ERROR" } })).toBe(false);
  });

  it("reconnecting for the first 10 s, then offline; connected while it answers", () => {
    const down = { since_ms: 0, tried_at: at(0) };
    expect(linkOf("workstation", at(30), null, 5_000).state).toBe("connected");
    expect(linkOf("workstation", at(30), down, RECONNECT_MS - 1).state).toBe("reconnecting");
    expect(linkOf("workstation", at(30), down, RECONNECT_MS).state).toBe("offline");
  });

  it("the banner says what is on screen is as of the last answer, and never that a job stopped", () => {
    const offline = linkOf("workstation", at(30), { since_ms: 0, tried_at: at(3) }, RECONNECT_MS);
    const words = linkBanner(offline, NOW);
    expect(words?.title).toBe("workstation does not answer. You see the last known state as of 09:59.");
    expect(words?.text).toMatch(/nothing is marked stopped because the main is away/);
    expect(linkBanner(linkOf("the main", null, { since_ms: 0, tried_at: at(0) }, RECONNECT_MS), NOW)?.title).toMatch(/^The main does not answer/);
  });

  it("a page that cannot reach its main draws no error of its own: the shell's banner says so (UX11-25)", async () => {
    const state = main({ down: true });
    open(state, "/workers");
    await waitFor(() => expect(screen.queryByText("Reading the workers")).toBeNull());
    expect(screen.getByRole("heading", { name: "Workers" })).toBeInTheDocument();
    expect(screen.queryByText("The workers did not load")).toBeNull();
    expect(screen.queryByText("Reconnecting to the main")).toBeNull();
  });
});

describe("a worker that stops answering", () => {
  it("the list marks its jobs unverifiable and its unconfirmed stop, never stopped", async () => {
    open(failing(), "/workers");
    await screen.findByText("old-laptop");
    const table = screen.getByRole("table", { name: "Workers" });
    expect(within(table).getByText("1 stop not confirmed")).toBeInTheDocument();
    expect(within(table).getByText("1 job unverifiable")).toBeInTheDocument();
    expect(screen.queryByText(/stopped/i)).toBeNull();
  });

  it("its page says how many jobs may still run there and that a stop was not confirmed", async () => {
    open(failing(), `/workers/${LAPTOP.id}`);
    expect(await screen.findByText("old-laptop did not answer 3 times. 1 job may still be running there.")).toBeInTheDocument();
    expect(screen.getByText("1 stop sent, not confirmed")).toBeInTheDocument();
  });

  it("a job on it is unverifiable: it may still run, and nothing offers a retry yet", async () => {
    open(failing(), `/jobs/${SILENT_JOB.id}`);
    expect(await screen.findByText("old-laptop did not answer 3 times. This job may still be running there.")).toBeInTheDocument();
    expect(screen.getAllByText("Unverifiable").length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /^Retry/ })).toBeNull();
  });
});

describe("a lost job", () => {
  it("Retry on the main sends --on main and opens the new job", async () => {
    const lost = jobRow({ id: "job_lost000005", target: LAPTOP.id, worker_id: LAPTOP.id, state: "lost", finished: at(10), error: { code: "WORKER_LOST", message: "old-laptop did not answer" } });
    const state = main({ jobs: [lost] });
    const router = open(state, `/jobs/${lost.id}`);
    const retry = await screen.findByRole("button", { name: "Retry" });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    fireEvent.click(await screen.findByRole("menuitem", { name: /\(the main\)/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/jobs/job_retry00005"));
    expect(sentOf(state, "jobs retry")).toEqual([["jobs", "retry", lost.id, "--on", "main"]]);
  });
});

describe("a stop the worker did not confirm", () => {
  it("Check again asks the worker with jobs import; Mark as lost anyway asks first, then sends --mark-lost", async () => {
    const state = failing();
    open(state, `/jobs/${UNCONFIRMED_JOB.id}`);
    expect(await screen.findByText("Stop sent, not confirmed")).toBeInTheDocument();
    // Both answers stand beside the job's name, once each.
    const header = screen.getByRole("button", { name: "Check again" }).parentElement as HTMLElement;
    expect(within(header).getByRole("button", { name: "Mark as lost anyway" })).toBeInTheDocument();
    press("Check again");
    await screen.findByText("Stop sent, not confirmed");
    expect(sentOf(state, `jobs import ${UNCONFIRMED_JOB.id}`).length).toBeGreaterThan(0);

    press("Mark as lost anyway");
    const dialog = await screen.findByRole("dialog", { name: `Mark job ${UNCONFIRMED_JOB.id} as lost?` });
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep waiting" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sentOf(state, `jobs cancel ${UNCONFIRMED_JOB.id} --mark-lost`)).toEqual([]);

    press("Mark as lost anyway");
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Mark as lost" }));
    await waitFor(() => expect(state.jobs.find((job) => job.id === UNCONFIRMED_JOB.id)?.state).toBe("lost"));
    expect(sentOf(state, `jobs cancel ${UNCONFIRMED_JOB.id} --mark-lost`)).toHaveLength(1);
  });

  it("a cancel the worker does not confirm leaves the job running with the stop not confirmed", async () => {
    const state = failing({ jobs: [SILENT_JOB] });
    open(state, `/jobs/${SILENT_JOB.id}`);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel job" }));
    expect(await screen.findByText("Stop sent, not confirmed")).toBeInTheDocument();
    expect(state.jobs[0]?.state).toBe("running");
  });
});

describe("results", () => {
  it("a result waiting in the spool says so and the job is not lost", async () => {
    open(failing(), `/jobs/${WAITING_JOB.id}`);
    expect(await screen.findByText("Finished on gpu-box, result waiting to be imported")).toBeInTheDocument();
  });

  it("a result that failed its hash shows both hashes and Retry import runs jobs import", async () => {
    const state = failing();
    open(state, `/jobs/${IMPORT_FAILED_JOB.id}`);
    expect(await screen.findByText("The result did not match its hash and was not imported")).toBeInTheDocument();
    expect(screen.getByText("a".repeat(16))).toBeInTheDocument();
    expect(screen.getByText("b".repeat(16))).toBeInTheDocument();
    press("Retry import");
    await waitFor(() => expect(state.jobs.find((job) => job.id === IMPORT_FAILED_JOB.id)?.state).toBe("succeeded"));
    expect(sentOf(state, `jobs import ${IMPORT_FAILED_JOB.id}`)).toHaveLength(1);
  });

  it("a worker's spool: results waiting, and full when it takes no new job", async () => {
    const spool = { running: 0, waiting: 2, kept: 2, bytes: 1_000, cap_bytes: 1_000, cap_jobs: 50, full: true };
    open(main({ reports: { [GPU.id]: { ...GPU_REPORT, spool } } }), `/workers/${GPU.id}`);
    expect(await screen.findByText("Spool full: the worker takes no new job")).toBeInTheDocument();
  });
});

describe("version skew", () => {
  it("a worker that refuses the main's version names the side to update and the command", async () => {
    const old = { ...GPU, state: "incompatible", reason: "node protocol 2 is not accepted: the worker speaks 1 to 1; update the worker" };
    open(main({ nodes: [old] }), `/workers/${GPU.id}`);
    expect(await screen.findByText("Next: at gpu-box's own console")).toBeInTheDocument();
    expect(screen.getByText("vth update install")).toBeInTheDocument();
  });
});

// Every text of the failure states has a Vietnamese entry unless it is a term (src/i18n/terms.ts) or data.
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));
const DATA = /^(workstation|gpu-box|old-laptop|spare|n_\w+|job_\w+|r_\w+|vth[- ]|https?:|\d|a{16}|b{16}|(ab|cd)+$|btc-1h|vnx-1d|backtest --|node protocol|.*(not found|locked|hash does not match|did not answer$|Failed to fetch).*)/;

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
  it("has an entry for every text of the failure states", async () => {
    const seen = new Set<string>();
    const note = () => untranslated().forEach((text) => seen.add(text));
    const visit = async (state: Main, address: string, ready: string | RegExp) => {
      open(state, address);
      await screen.findAllByText(ready);
      note();
      cleanup();
    };
    await visit(failing(), "/workers", "1 job unverifiable");
    await visit(failing(), `/workers/${LAPTOP.id}`, /did not answer 3 times/);
    await visit(failing(), `/jobs/${SILENT_JOB.id}`, /This job may still be running there/);
    await visit(failing(), `/jobs/${WAITING_JOB.id}`, /result waiting to be imported/);
    await visit(failing(), `/jobs/${IMPORT_FAILED_JOB.id}`, "Retry import");
    open(failing(), `/jobs/${UNCONFIRMED_JOB.id}`);
    fireEvent.click(await screen.findByRole("button", { name: "Mark as lost anyway" }));
    await screen.findByRole("dialog");
    note();
    cleanup();
    const old = { ...GPU, state: "incompatible", reason: "node protocol 2 is not accepted: the worker speaks 1 to 1; update the worker" };
    const spool = { running: 0, waiting: 2, kept: 2, bytes: 1_000, cap_bytes: 1_000, cap_jobs: 50, full: true };
    await visit(main({ nodes: [old], reports: { [GPU.id]: { ...GPU_REPORT, spool } } }), `/workers/${GPU.id}`, "vth update install");
    expect([...seen].sort()).toEqual([]);
  });
});
