import { act, cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { forgetViewer } from "../src/api/nodes";
import { setTransport } from "../src/api/transport";
import { I18nBridge } from "../src/i18n";
import { TERMS } from "../src/i18n/terms";
import { translate } from "../src/i18n/translate";
import { vi as CATALOG } from "../src/i18n/vi";
import { I18nProvider } from "../src/lib/i18n";
import { systemRoutes } from "../src/routes/system";
import { FP, GONE, GPU, GPU_REPORT, LAPTOP, MAIN_REPORT, OTHER_FP, RUNNING_JOB, installMain, jobRow, main, sentOf, type Main } from "./fixtures/workers";
import { FIXTURE_RUN, FIXTURE_SCHEDULE_MORNING } from "./fixtures/schedules";
import { RAN_ON_MAIN } from "../src/screens/workers/jobs/jobs";

// The Workers, Add worker, worker, Jobs and job pages (DIST-06) at their addresses, on a fake main: each state the
// person sees, what each press sends, and a Vietnamese entry for every text.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

vi.mock("../src/api/desktop", () => ({ isDesktop: () => false }));

function open(state: Main, address: string) {
  installMain(state);
  const router = createMemoryRouter([...systemRoutes, { path: "/schedules", element: null }], { initialEntries: [address] });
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
  forgetViewer();
});

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

/** A command schedule that names gpu-box, its last run, and the job of that run. */
const LOGIN = { ...FIXTURE_SCHEDULE_MORNING, id: "daily-login", name: "Daily login", kind: "command" as const, command: "login", prompt: null, on: GPU.id };
const LOGIN_RUN = { ...FIXTURE_RUN, bot_id: "analyst", schedule_id: "daily-login", run_id: "daily-login.1", kind: "command" as const, session_id: null, exit_code: 3, duration_ms: 4000, log: "logs/analyst/daily-login.1.log", node_id: GPU.id, job_id: "job_sched00001" };
const LOGIN_JOB = jobRow({ id: "job_sched00001", command: "bots command", argv: ["bots", "command", "analyst", "login", "daily-login.1"], state: "failed", finished: "2026-12-19T09:59:50Z", error: { code: "SCHEDULE_FAILED", message: "command 'login' exited with code 3" } });

describe("Schedules placed here", () => {
  it("lists on a worker's page the command schedules that name it, and opens one", async () => {
    const router = open(main({ schedules: [LOGIN, FIXTURE_SCHEDULE_MORNING] }), `/workers/${GPU.id}`);
    const table = await screen.findByRole("table", { name: "Schedules placed on gpu-box" });
    expect(within(table).getByText("Daily login")).toBeInTheDocument();
    expect(within(table).getByText("login")).toBeInTheDocument();
    expect(within(table).queryByText("Morning report")).not.toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: /Open schedule Daily login$/ }));
    expect(`${router.state.location.pathname}${decodeURIComponent(router.state.location.search)}`).toBe("/schedules?schedule=analyst:daily-login");
  });

  it.each(["/workers/workstation", "/workers/main"])("lists every agent task on the main's own page, %s", async (address) => {
    open(main({ schedules: [LOGIN, FIXTURE_SCHEDULE_MORNING] }), address);
    const table = await screen.findByRole("table", { name: "Schedules placed on workstation" });
    expect(within(table).getByText("Morning report")).toBeInTheDocument();
    expect(within(table).getByText("Agent task")).toBeInTheDocument();
    expect(within(table).queryByText("Daily login")).not.toBeInTheDocument();
  });

  it("says that their runs are skipped while the worker is away, and nothing of the kind on a revoked one", async () => {
    open(main({ schedules: [{ ...LOGIN, on: LAPTOP.id }] }), `/workers/${LAPTOP.id}`);
    expect(await screen.findByText("These schedules are skipped while old-laptop is not ready.")).toBeInTheDocument();
    cleanup();
    open(main({ schedules: [] }), "/workers/n_gone000000003");
    await screen.findByRole("heading", { level: 1, name: "spare" });
    expect(screen.queryByText("Schedules placed here")).not.toBeInTheDocument();
  });

  it("keeps the page when the schedules cannot be read", async () => {
    open(main({ failing: { "bots schedules": "the schedules file is locked" } }), `/workers/${GPU.id}`);
    expect(await screen.findByText("The schedules placed here could not be read.")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Datasets on gpu-box" })).toBeInTheDocument();
  });
});

describe("a schedule's job", () => {
  it("is of the kind Schedule, and the list says so", async () => {
    open(main({ jobs: [LOGIN_JOB] }), "/jobs");
    expect(await screen.findByText(/a command schedule's run placed on a worker is a job of kind Schedule\.$/)).toBeInTheDocument();
    cleanup();
    open(main({ jobs: [LOGIN_JOB], schedules: [LOGIN], scheduleRuns: [LOGIN_RUN] }), `/jobs/${LOGIN_JOB.id}`);
    expect(await screen.findByText(/^Schedule, created /)).toBeInTheDocument();
  });

  it("names its schedule, says how the command ended, and offers no retry", async () => {
    const router = open(main({ jobs: [LOGIN_JOB], schedules: [LOGIN], scheduleRuns: [LOGIN_RUN] }), `/jobs/${LOGIN_JOB.id}`);
    expect(await screen.findByText("Started by schedule")).toBeInTheDocument();
    expect(screen.getByText("Kept with the run")).toBeInTheDocument();
    expect(screen.getByText("Exit").closest("div")).toHaveTextContent("Exit3");
    expect(screen.getByText("1 of 1")).toBeInTheDocument();
    expect(screen.getByText(/^A schedule run is not retried/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Retry/ })).not.toBeInTheDocument();
    press("Daily login schedule page");
    expect(router.state.location.pathname).toBe("/schedules");
  });

  it("says that a lost one may still have run there", async () => {
    const lost = { ...LOGIN_JOB, state: "lost", error: { code: "LOST", message: "no answer" } };
    open(main({ jobs: [lost], schedules: [LOGIN], scheduleRuns: [] }), `/jobs/${lost.id}`);
    expect(await screen.findByText("Failed: worker lost")).toBeInTheDocument();
    expect(screen.getByText(/It may still have run there\. Nothing was retried\./)).toBeInTheDocument();
  });
});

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
    expect(screen.getByText("0.9.4, the same as the main")).toBeInTheDocument();
    expect(screen.getByText("speaks protocol 1")).toBeInTheDocument();
  });

  describe("Accepts commands", () => {
    const SERVE = "vth serve --node --accept-commands";
    const accepts = async (state: Main, node = GPU) => {
      open(state, `/workers/${node.id}`);
      await screen.findByRole("heading", { level: 1, name: node.name });
      return (await screen.findByText("Accepts commands")).closest("div")?.textContent;
    };

    it("is Yes for a worker whose report has the job, with no command to type", async () => {
      expect(await accepts(main({ reports: { [GPU.id]: { ...GPU_REPORT, accepts: ["backtest", "bots command"] } } }))).toBe("Accepts commandsYes");
      expect(screen.queryByText(SERVE)).not.toBeInTheDocument();
    });

    it("is No else, with the command to copy and to type at the worker's own console", async () => {
      const write = vi.fn(async () => undefined);
      vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: write } });
      expect(await accepts(main())).toBe("Accepts commandsNo");
      expect(screen.getByText("gpu-box does not run command schedules. To let it, type this at its own console:")).toBeInTheDocument();
      expect(screen.getByText(SERVE)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /^Copy .*Command for gpu-box's console/ }));
      await settle();
      expect(write).toHaveBeenCalledWith(SERVE);
      vi.unstubAllGlobals();
      // The page never turns it on.
      expect(screen.queryByRole("button", { name: /accept/i })).not.toBeInTheDocument();
      for (const text of ["Accepts commands", "gpu-box does not run command schedules. To let it, type this at its own console:", "Command for gpu-box's console"]) {
        expect(translate(text, "vi"), text).not.toBe(text);
      }
    });

    it("is unchecked while the worker is checked", async () => {
      const node = { ...GPU, state: "checking", checked: null, verified: null };
      expect(await accepts(main({ nodes: [node], reports: {} }), node)).toBe("Accepts commandsunchecked");
      expect(screen.queryByText(SERVE)).not.toBeInTheDocument();
    });

    it("is unverifiable for one that does not answer, that is revoked, or that does not say", async () => {
      expect(await accepts(main(), LAPTOP)).toBe("Accepts commandsunverifiable");
      expect(screen.queryByText(SERVE)).not.toBeInTheDocument();
      cleanup();
      expect(await accepts(main(), GONE)).toBe("Accepts commandsunverifiable");
      cleanup();
      const { accepts: _, ...older } = GPU_REPORT;
      expect(await accepts(main({ reports: { [GPU.id]: older } }))).toBe("Accepts commandsunverifiable");
      expect(screen.queryByText(SERVE)).not.toBeInTheDocument();
    });
  });

  it("renames a worker from its row menu: nodes rename with the name typed", async () => {
    const state = main();
    open(state, "/workers");
    await screen.findByText("gpu-box");
    const table = screen.getByRole("table", { name: "Workers" });
    fireEvent.click(within(table).getByRole("button", { name: `Actions of ${GPU.id}` }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Rename" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Worker name", { exact: false }), { target: { value: "gpu-main" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save name" }));
    await settle();
    expect(sentOf(state, "nodes rename")).toEqual([["nodes", "rename", GPU.id, "--name", "gpu-main"]]);
    expect(await screen.findByText("gpu-main")).toBeInTheDocument();
  });

  it("a name another worker has is refused, by the page and by the main, and the dialog stays", async () => {
    const state = main();
    open(state, `/workers/${GPU.id}`);
    fireEvent.click(await screen.findByRole("button", { name: "Rename" }));
    const dialog = await screen.findByRole("dialog");
    const field = within(dialog).getByLabelText("Worker name", { exact: false });
    fireEvent.change(field, { target: { value: "old-laptop" } });
    expect(within(dialog).getByText("Another machine is called old-laptop.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Save name" })).toBeDisabled();
    // A revoked worker's name is free; a worker added meanwhile is refused by the main.
    state.refusing = { "nodes rename": { code: "NAME_TAKEN", message: "the name 'spare' is taken by worker n_new0000000009; choose another" } };
    fireEvent.change(field, { target: { value: "spare" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save name" }));
    expect(await within(dialog).findByText(/the name 'spare' is taken by worker/)).toBeInTheDocument();
  });

  it("a reconnecting worker says its try, and its facts and spool as of its last good check", async () => {
    const lastGood = new Date(Date.now() - 120_000).toISOString();
    const facts = { version: "0.9.4", protocol: { min: 1, max: 1 }, os: "Linux 6.8", datasets: 3, plugins: 2 };
    const node = { ...GPU, state: "reconnecting", reason: "no answer to try 2 of 5: https://100.101.102.140:8765 did not answer (ConnectError)", facts, facts_current: false, last_ready_at: lastGood, spool: { count: 3, bytes: 41_000_000, cap: 200_000_000 } };
    open(main({ nodes: [node], reports: {} }), "/workers");
    expect(await screen.findByText("no answer: try 2 of 5")).toBeInTheDocument();
    expect(screen.getByText("3 datasets, 2 plugins, as of 2 min ago")).toBeInTheDocument();
    cleanup();
    open(main({ nodes: [node], reports: {} }), `/workers/${GPU.id}`);
    expect(await screen.findByText("try 2 of 5")).toBeInTheDocument();
    expect(screen.getByText(/as of 2 min ago, its last good check: unverifiable now/)).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Spool of gpu-box" }).getAttribute("aria-valuetext")).toMatch(/^\d+(\.\d)? MB of \d+(\.\d)? MB$/);
    expect(screen.getByText(/^3 results waiting \(.+ spool\), as of 2 min ago$/)).toBeInTheDocument();
    expect(screen.getByText("Linux 6.8")).toBeInTheDocument();
  });

  it("seen from a paired laptop (the main refuses it nodes self): no Add, Rename or Revoke", async () => {
    open(main({ remote: true }), "/workers");
    expect((await screen.findAllByText(/Only at the main's own console/)).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Add worker" })).toBeNull();
  });

  it("names a package by its id and tier with the mark, and by the package's name when its row has neither", async () => {
    const before = MAIN_REPORT.plugins;
    MAIN_REPORT.plugins = [
      { name: "vth-data-bybit", version: "1.0.0", display: "equitysi.bybit", tier: "official" },
      { name: "vth-data-okx", version: "1.0.0", display: "kimnt93.okx", tier: "community" },
      { name: "vth-ta-extra", version: "1.2.0" },
    ];
    try {
      open(main(), `/workers/${GPU.id}`);
      const table = await screen.findByRole("table", { name: "Plugins on gpu-box" });
      const row = (name: string) => within(table).getByText(name).closest("[role=row], tr") as HTMLElement;
      expect(row("bybit").querySelector("[translate=no][dir=ltr]")).toHaveTextContent(/^bybit$/);
      expect(within(row("bybit")).getByText("Official - EquitySI")).toBeInTheDocument();
      expect(row("okx").querySelector("[translate=no][dir=ltr]")).toHaveTextContent(/^kimnt93\/okx$/);
      expect(within(row("okx")).getByText("Community")).toBeInTheDocument();
      expect(row("vth-ta-extra").querySelector("[data-tier]")).toBeNull();
      expect(screen.getByText("vth plugins install vth-data-bybit")).toBeInTheDocument();
    } finally {
      MAIN_REPORT.plugins = before;
    }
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
    press("Check");
    await settle();
  }
  const CHECK = ["nodes", "add", "https://100.101.102.150:8765", "--code", "ABCD-EFGH", "--fp", FP, "--check"];

  it("Check asks the worker through the fingerprint typed, stores nothing, and shows who answered", async () => {
    const state = main();
    open(state, "/workers/add");
    expect(await screen.findByText("vth nodes pair-code")).toBeInTheDocument();
    await fill(FP);
    expect(sentOf(state, "nodes add")).toEqual([CHECK]);
    expect(screen.getByText("Fingerprint the worker answered with")).toBeInTheDocument();
    expect(screen.getAllByText((FP.toUpperCase().match(/../g) ?? []).join(":")).length).toBeGreaterThan(0);
    expect(screen.getByText("render-node")).toBeInTheDocument();
    expect(screen.getByText("n_new0000000009")).toBeInTheDocument();
    expect(screen.getByText(/^valid for [34]:\d\d$/)).toBeInTheDocument();
  });

  it("They differ stops the flow and pairs nothing", async () => {
    const state = main();
    open(state, "/workers/add");
    await fill(FP);
    press("They differ");
    expect(screen.getByText("Stop: do not continue")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "They match" })).toBeNull();
    expect(sentOf(state, "nodes add")).toEqual([CHECK]);
  });

  it("They match, then the name (its host name, changed) and Add worker: nodes add with the pin and the name", async () => {
    const state = main();
    open(state, "/workers/add");
    await fill(FP);
    press("They match");
    const name = screen.getByLabelText("Name", { exact: false });
    expect(name).toHaveValue("render-node");
    fireEvent.change(name, { target: { value: "gpu-box-2" } });
    press("Add worker");
    await settle();
    expect(sentOf(state, "nodes add").at(-1)).toEqual(["nodes", "add", "https://100.101.102.150:8765", "--code", "ABCD-EFGH", "--fp", FP, "--name", "gpu-box-2"]);
    expect(screen.getByText("gpu-box-2 added")).toBeInTheDocument();
  });

  it("a name another worker has: the main's refusal under the name, and Add worker stays", async () => {
    const state = main({ refusing: {} });
    open(state, "/workers/add");
    await fill(FP);
    press("They match");
    state.refusing = { "nodes add": { code: "NAME_TAKEN", message: "the name 'gpu-box' is taken by worker n_gpu0000000001; choose another" } };
    press("Add worker");
    await settle();
    expect(screen.getByText("That name is taken")).toBeInTheDocument();
    expect(screen.getByLabelText("Name", { exact: false })).toBeInTheDocument();
  });

  it("a worker that answers with another certificate stops the flow at Check", async () => {
    const state = main({ failing: { "nodes add": `the certificate of 100.101.102.150:8765 has fingerprint ${OTHER_FP}, not the pinned ${FP}` } });
    open(state, "/workers/add");
    await fill(FP);
    expect(screen.getByText("Stop: the fingerprint differs")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start again" })).toBeInTheDocument();
  });

  it("a wrong code says the tries left and stays on the code", async () => {
    const message = "the worker refused the code: it is wrong (2 tries left); read it again on the worker's console, or make a new one at the worker with: vth nodes pair-code";
    open(main({ refusing: { "nodes add": { code: "PAIR_CODE_WRONG", message } } }), "/workers/add");
    await fill(FP);
    expect(screen.getByText("The code is wrong")).toBeInTheDocument();
    expect(screen.getByText(/^2 tries left before the worker stops taking codes for a minute/)).toBeInTheDocument();
    expect(screen.getByLabelText("Pairing code", { exact: false })).toBeInTheDocument();
  });

  it("a used and an expired code each say so", async () => {
    open(main({ refusing: { "nodes add": { code: "PAIR_CODE_USED", message: "the code was used already; make a new one at the worker with: vth nodes pair-code" } } }), "/workers/add");
    await fill(FP);
    expect(screen.getByText("The code was used already")).toBeInTheDocument();
    cleanup();
    open(main({ refusing: { "nodes add": { code: "PAIR_CODE_EXPIRED", message: "the code expired; make a new one at the worker with: vth nodes pair-code" } } }), "/workers/add");
    await fill(FP);
    expect(screen.getByText("The code expired")).toBeInTheDocument();
  });

  it("too many wrong codes: the wait counts down and Check is off until it ends", async () => {
    open(main({ refusing: { "nodes add": { code: "PAIR_RATE_LIMITED", message: "the worker takes no code for 42 s: too many wrong codes" } } }), "/workers/add");
    await fill(FP);
    expect(screen.getByText(/^Too many wrong codes: wait 0:4[12]$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check" })).toBeDisabled();
  });

  it("a cloned worker: its own identity first, with vth nodes reset-id to run at its console", async () => {
    const message = "worker n_gpu0000000001 is already added as gpu-box at https://100.101.102.140:8765; this computer answers with the same node id: when its home is a copy of that one, run vth nodes reset-id at its console; to pair it again, first run: vth nodes revoke n_gpu0000000001";
    open(main({ refusing: { "nodes add": { code: "NODE_ID_CLASH", message } } }), "/workers/add");
    await fill(FP);
    expect(screen.getByText("This worker needs its own identity")).toBeInTheDocument();
    expect(screen.getByText(/the same as gpu-box's/)).toBeInTheDocument();
    expect(screen.getByText("vth nodes reset-id")).toBeInTheDocument();
    expect(screen.getByText("Next: at this worker's own console")).toBeInTheDocument();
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

  it("a worker job's page: its log tail, the result's hash and import time, and its start of 3", async () => {
    const log = [
      { at: "2026-12-19T09:58:10Z", text: "loading vnx-1d", error: false },
      { at: "2026-12-19T09:59:40Z", text: "bars written", error: false },
    ];
    const done = jobRow({ id: "job_hash000007", state: "succeeded", finished: "2026-12-19T09:59:50Z", result_ref: "r_7f3a", starts: 2, failed_starts: 1, result_sha256: "ab".repeat(32), imported_at: "2026-12-19T09:59:55Z", log });
    const state = main({ jobs: [done] });
    open(state, `/jobs/${done.id}`);
    expect(await screen.findByText("bars written")).toBeInTheDocument();
    expect(sentOf(state, "jobs show")).toContainEqual(["jobs", "show", done.id, "--log"]);
    expect(screen.getByText("ab".repeat(32))).toBeInTheDocument();
    expect(screen.getByText("checked: it matches what the worker sent")).toBeInTheDocument();
    expect(screen.getByText("2 of 3 (1 failed)")).toBeInTheDocument();
  });

  it("a job that failed its 3 starts says no more start is tried", async () => {
    const failed = jobRow({ id: "job_start00008", state: "failed", finished: "2026-12-19T09:59:50Z", starts: 3, failed_starts: 3, error: { code: "WORKER_BUSY", message: "gpu-box runs another job" } });
    open(main({ jobs: [failed] }), `/jobs/${failed.id}`);
    expect(await screen.findByText("Started 3 times and failed: stopped")).toBeInTheDocument();
    expect(screen.getByText("3 of 3 (3 failed)")).toBeInTheDocument();
  });

  it("a filter on one state and one worker is sent to the main", async () => {
    const state = main();
    open(state, `/jobs?state=failed&worker=${GPU.id}`);
    await screen.findByRole("table", { name: "Jobs" });
    expect(sentOf(state, "jobs list")).toContainEqual(["jobs", "list", "--limit", "200", "--state", "failed", "--worker", GPU.id]);
  });

  it("a job the main does not know says so", async () => {
    open(main(), "/jobs/job_nope");
    expect(await screen.findByText(/job 'job_nope' not found/)).toBeInTheDocument();
  });
});

// Every text of these pages has a Vietnamese entry unless it is a term (src/i18n/terms.ts) or data.
const PHRASES = [...TERMS].sort((a, b) => b.length - a.length).map((term) => new RegExp(`(?<![\\p{L}\\p{N}_-])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}_-])`, "giu"));
const DATA = /^(workstation|gpu-box|old-laptop|spare|render-node|n_\w+|job_\w+|r_\w+|vth[- ]|https?:|\d|[0-9A-F]{2}(:[0-9A-F]{2})+$|ABCD-EFGH|(ab|cd)+$|btc-1h|vnx-1d|backtest --|.*(not found|locked|refused the code|not the pinned|takes no code|is taken by|already used).*)/;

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
    const state = main();
    open(state, "/workers/add");
    await screen.findByRole("button", { name: "Next: on this main" });
    note();
    press("Next: on this main");
    press("Check");
    note();
    fireEvent.change(screen.getByLabelText("Worker address", { exact: false }), { target: { value: "https://100.101.102.150:8765" } });
    fireEvent.change(screen.getByLabelText("Pairing code", { exact: false }), { target: { value: "abcdefgh" } });
    fireEvent.change(screen.getByLabelText("Fingerprint", { exact: false }), { target: { value: FP } });
    press("Check");
    await settle();
    note();
    press("They match");
    note();
    state.refusing = { "nodes add": { code: "NODE_ID_CLASH", message: "the worker has this main's own node id" } };
    press("Add worker");
    await settle();
    note();
    cleanup();
    const message = "the worker refused the code: it is wrong (2 tries left); read it again";
    for (const [code, text] of [["PAIR_CODE_WRONG", message], ["PAIR_RATE_LIMITED", "the worker takes no code for 42 s"], ["PAIR_CODE_USED", "the code was already used"], ["NAME_TAKEN", "the name 'spare' is taken by worker n_spare00000003; choose another"]] as const) {
      open(main({ refusing: { "nodes add": { code, message: text } } }), "/workers/add");
      await screen.findByRole("button", { name: "Next: on this main" });
      press("Next: on this main");
      fireEvent.change(screen.getByLabelText("Worker address", { exact: false }), { target: { value: "https://100.101.102.150:8765" } });
      fireEvent.change(screen.getByLabelText("Pairing code", { exact: false }), { target: { value: "abcdefgh" } });
      fireEvent.change(screen.getByLabelText("Fingerprint", { exact: false }), { target: { value: FP } });
      press("Check");
      await settle();
      note();
      cleanup();
    }
    expect([...seen].sort()).toEqual([]);
  });

  it("has an entry for every text of the schedules placed on a node and of a schedule's job", async () => {
    const seen = new Set<string>();
    const note = () => untranslated().forEach((text) => seen.add(text));
    const schedules = [LOGIN, FIXTURE_SCHEDULE_MORNING];
    open(main({ schedules }), `/workers/${GPU.id}`);
    await screen.findByText("Daily login");
    note();
    cleanup();
    open(main({ schedules: [], nodes: [{ ...GPU, state: "unverifiable" }] }), `/workers/${GPU.id}`);
    await screen.findByText("No schedule runs here");
    note();
    cleanup();
    for (const state of ["running", "failed", "lost"]) {
      const job = { ...LOGIN_JOB, state, error: state === "running" ? null : { code: "SCHEDULE_FAILED", message: null } };
      open(main({ jobs: [job], schedules, scheduleRuns: [state === "running" ? { ...LOGIN_RUN, status: "running", log: null } : LOGIN_RUN] }), `/jobs/${job.id}`);
      await screen.findByText("Started by schedule");
      note();
      cleanup();
    }
    expect([...seen].filter((text) => !["Daily login", "Analyst", "SCHEDULE_FAILED"].includes(text) && !text.startsWith("Cron ")).sort()).toEqual([]);
  });

  it("has an entry for every text of a worker's page and the list as of their last check", async () => {
    const seen = new Set<string>();
    const note = () => untranslated().forEach((text) => seen.add(text));
    const facts = { version: "0.9.3", protocol: { min: 1, max: 1 }, os: "Linux 6.8", datasets: 3, plugins: 2 };
    const node = { ...GPU, state: "reconnecting", reason: "no answer to try 2 of 5: x", facts, facts_current: false, last_ready_at: new Date(Date.now() - 120_000).toISOString(), spool: { count: 3, bytes: 41_000_000, cap: 200_000_000 } };
    open(main({ nodes: [node], reports: {} }), "/workers");
    await screen.findByText("no answer: try 2 of 5");
    note();
    cleanup();
    open(main({ nodes: [node], reports: {} }), `/workers/${GPU.id}`);
    await screen.findByText("try 2 of 5");
    fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    await screen.findByRole("dialog");
    note();
    cleanup();
    open(main({ reports: { [GPU.id]: { ...GPU_REPORT, version: "0.9.5" } } }), `/workers/${GPU.id}`);
    await screen.findByRole("table", { name: "Datasets on gpu-box" });
    note();
    cleanup();
    const done = jobRow({ id: "job_hash000007", state: "succeeded", finished: "2026-12-19T09:59:50Z", result_ref: "r_7f3a", starts: 3, failed_starts: 3, result_sha256: "ab".repeat(32), imported_at: "2026-12-19T09:59:55Z" });
    open(main({ jobs: [done] }), `/jobs/${done.id}`);
    await screen.findByText("3 of 3 (3 failed)");
    note();
    expect([...seen].sort()).toEqual([]);
  });
});
