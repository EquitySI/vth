import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { BotCommandInfo } from "../src/api/bot-commands";
import { forgetViewer } from "../src/api/nodes";
import type { NodeRow, ReadyReport } from "../src/api/nodes-types";
import type { BoardRun, RunInfo, ScheduleInfo } from "../src/api/schedules-types";
import { type Envelope, setTransport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { BotRuns } from "../src/screens/schedules/BotRuns";
import { createSchedulesApi } from "../src/screens/schedules/client";
import { limitReached } from "../src/screens/schedules/format";
import { pickValue, selectControl } from "../src/design/primitives/testing";
import { ScheduleRuns } from "../src/pages/ScheduleRuns";
import { Schedules } from "../src/pages/Schedules";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { FIXTURE_RUN, FIXTURE_SCHEDULE_DETAIL, FIXTURE_SCHEDULE_PREVIEW, FIXTURE_SCHEDULE_REPEAT, FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";
import { GONE, GPU, GPU_REPORT, LAPTOP, MAIN_ID, MAIN_REPORT } from "./fixtures/workers";
import { translate } from "../src/i18n/translate";
import { missing, textsOf } from "./i18n-words";

// Where a command schedule runs: Runs on in its form, the Node column and the two states of a worker on its runs, and
// the fact and the notice on its page. The pages read `nodes list` and `nodes ready` over a fake main.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const LOGIN: BotCommandInfo = {
  bot_id: "analyst", name: "login", program: "/usr/bin/python3", args: ["/srv/login.py"], cwd: null, files: ["/usr/bin/python3", "/srv/login.py"],
  timeout_seconds: 120, env: [], secret_env: [], secret_out: [], registered_at: "2026-12-21T05:00:00Z", state: "ok", problem: null,
};
const SECRET: BotCommandInfo = { ...LOGIN, name: "with-secret", secret_env: ["API_KEY"] };
const MUTE: NodeRow = { ...GPU, id: "n_mute000000004", name: "mute-box" };
const TAKES: ReadyReport = { ...GPU_REPORT, accepts: ["backtest", "bots command"] };
const SCHEDULE: ScheduleInfo = { ...FIXTURE_SCHEDULE_REPEAT, id: "daily-login", name: "Daily login", kind: "command", command: "login", prompt: null, on: "main" };
const RUN: RunInfo = { ...FIXTURE_RUN, bot_id: "analyst", schedule_id: "daily-login", run_id: "daily-login.1", kind: "command", session_id: null, status: "ok", error: null, exit_code: 0, log: "logs/analyst/daily-login.1.log", node_id: GPU.id, job_id: "job_sched00001" };
const SKIPPED: RunInfo = { ...RUN, run_id: "daily-login.2", status: "skipped", reason: "placement", node_id: null, job_id: null, log: null, exit_code: null, error: { code: "PLACEMENT_REFUSED", message: "old-laptop: did not answer" } };
const LOST: RunInfo = { ...RUN, run_id: "daily-login.3", status: "failed", job_id: "job_sched00003", log: null, exit_code: null, error: { code: "LOST", message: "no answer for 90 s" } };
const HERE: RunInfo = { ...RUN, run_id: "daily-login.4", node_id: null, job_id: null };

interface Main {
  item?: ScheduleInfo;
  runs?: RunInfo[];
  remote?: boolean;
  nodesFail?: boolean;
}

const sent: string[][] = [];
const sentOf = (words: string) => sent.filter((argv) => argv.join(" ").startsWith(words));

function install({ item = SCHEDULE, runs = [], remote, nodesFail }: Main) {
  const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
  const reports: Record<string, ReadyReport> = {
    [GPU.id]: TAKES,
    [MUTE.id]: { ...GPU_REPORT, node_id: MUTE.id },
    [LAPTOP.id]: { node_id: LAPTOP.id, ready: false, reasons: ["did not answer"], state: "unverifiable" },
  };
  const answer = (argv: string[]): Envelope => {
    const key = argv.slice(0, 3).join(" ");
    if (argv[0] === "nodes") {
      if (remote) throw new Error("the gateway failed (403)");
      if (argv[1] === "list" && nodesFail) return { ok: false, schema: "vt.error.v1", error: { code: "ERROR", message: "the node store is locked" } };
      if (argv[1] === "list") return ok({ node_id: MAIN_ID, items: [GPU, MUTE, LAPTOP, GONE] });
      if (argv[1] === "ready") return ok(argv[2] ? reports[argv[2]] : MAIN_REPORT);
      return ok({ role: "main" });
    }
    if (key.startsWith("bots list")) return ok(FIXTURE_BOTS_LIST);
    if (key === "bots commands list") return ok({ bot_id: "analyst", items: [LOGIN, SECRET], total: 2 });
    if (key === "bots secrets list") return ok({ bot_id: "analyst", names: ["API_KEY"], total: 1 });
    if (key !== "bots schedules " + argv[2]) return ok({ items: [] });
    switch (argv[2]) {
      case "list":
        return ok({ items: [item], total: 1, scheduler: { enabled: true, running: true } });
      case "runs":
        return ok({ bot_id: "analyst", schedule_id: "daily-login", items: runs, total: runs.length });
      case "log":
        return ok({ bot_id: "analyst", run_id: argv.at(-1), lines: ["started", "done"] });
      case "preview":
        return ok(FIXTURE_SCHEDULE_PREVIEW);
      case "board":
        return ok({ ...FIXTURE_SCHEDULES_BOARD, runs: runs.map((run): BoardRun => ({ ...run, bot_name: "Analyst", schedule_name: "Daily login" })) });
      default:
        return ok({ ...item, next_runs: FIXTURE_SCHEDULE_DETAIL.next_runs, saved: true });
    }
  };
  setTransport({
    async run(argv) {
      sent.push(argv);
      return answer(argv);
    },
    stream: () => ({ cancel() {}, done: new Promise(() => undefined) }),
  });
}

function Probe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function open(address: string, main: Main = {}) {
  install(main);
  render(
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <MemoryRouter initialEntries={[address]}>
        {address.startsWith("/schedules/runs") ? <ScheduleRuns /> : <Schedules />}
        <Probe />
      </MemoryRouter>
    </DeviceProvider>,
  );
}

const where = () => screen.getByTestId("location").textContent;
const DATA = [GPU.name, MUTE.name, LAPTOP.name, "workstation", "Daily login", "login", "with-secret", "Analyst", "Asia/Ho_Chi_Minh", "old-laptop: did not answer", "/schedules"];
const untranslated = (root: ParentNode) => missing(textsOf(root)).filter((text) => !DATA.some((one) => text === one || (one.startsWith("/") && text.startsWith(one))));

afterEach(() => {
  cleanup();
  sent.length = 0;
  setTransport(null);
  forgetViewer();
});

describe("Runs on in the schedule form", () => {
  const openForm = async (main: Main = {}) => {
    open("/schedules", main);
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog", { name: "New schedule" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Daily login" } });
    return dialog;
  };
  const pickCommand = async (dialog: HTMLElement, name = "login") => {
    fireEvent.click(within(dialog).getByRole("radio", { name: "Command" }));
    pickValue("Agent", "analyst", dialog);
    await waitFor(() => expect(selectControl("Command", dialog)).toBeInTheDocument());
    pickValue("Command", name, dialog);
  };

  it("lists this main and the paired workers, and says why one cannot take the command", async () => {
    const dialog = await openForm();
    await pickCommand(dialog);
    await waitFor(() => expect(sentOf("nodes ready")).toHaveLength(4));
    await within(dialog).findByText(/^Runs on workstation, this main\./);
    fireEvent.click(selectControl("Runs on", dialog));
    const options = screen.getAllByRole("option");
    expect(options.map((option) => /workstation \(main\)|gpu-box|mute-box|old-laptop|spare/.exec(option.textContent ?? "")?.[0])).toEqual(["workstation (main)", "gpu-box", "mute-box", "old-laptop"]);
    expect(options[1]).toHaveTextContent("Ready: accepts commands");
    expect(options[2]).toHaveTextContent("mute-box does not accept commands.");
    expect(options[2]).toHaveAttribute("aria-disabled", "true");
    expect(options[3]).toHaveTextContent("old-laptop is offline: did not answer");
    expect(options[3]).not.toHaveAttribute("aria-disabled", "true");
    expect(screen.queryByText("Auto")).not.toBeInTheDocument();
  });

  it("sends the worker picked with --on, and nothing for the main", async () => {
    const dialog = await openForm();
    await pickCommand(dialog);
    await within(dialog).findByText(/^Runs on workstation, this main\./);
    pickValue("Runs on", GPU.id, dialog);
    expect(within(dialog).getByText(/^Runs on gpu-box: the worker you named\. If it is not ready at run time the run is skipped/)).toBeInTheDocument();
    expect(untranslated(dialog)).toEqual([]);
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Create" })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(sentOf("bots schedules add")).toHaveLength(1));
    expect(sentOf("bots schedules add")[0]?.slice(3, 9)).toEqual(["--name", "Daily login", "--command", "login", "--on", GPU.id]);
    cleanup();
    sent.length = 0;
    const again = await openForm();
    await pickCommand(again);
    await waitFor(() => expect(within(again).getByRole("button", { name: "Create" })).toBeEnabled());
    fireEvent.click(within(again).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(sentOf("bots schedules add")).toHaveLength(1));
    expect(sentOf("bots schedules add")[0]).not.toContain("--on");
  });

  it("warns about a worker that is away, and locks a command with secrets to the main", async () => {
    const dialog = await openForm();
    await pickCommand(dialog);
    await within(dialog).findByText(/^Runs on workstation, this main\./);
    pickValue("Runs on", LAPTOP.id, dialog);
    expect(within(dialog).getByText("old-laptop is offline. Runs will be skipped: worker not ready (offline).")).toBeInTheDocument();
    pickValue("Command", "with-secret", dialog);
    expect(within(dialog).getByText("Stays on this main: this command uses secrets (API_KEY). No credential leaves the main.")).toBeInTheDocument();
    expect(selectControl("Runs on", dialog)).toBeDisabled();
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Create" })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(sentOf("bots schedules add")).toHaveLength(1));
    expect(sentOf("bots schedules add")[0]).not.toContain("--on");
  });

  it("has a fixed line for an agent task and reads no worker for it", async () => {
    const dialog = await openForm();
    expect(within(dialog).getByText("Runs on: this main. Agent tasks on a worker:")).toBeInTheDocument();
    expect(within(dialog).getByText("Not available yet")).toBeInTheDocument();
    expect(sentOf("nodes")).toEqual([]);
  });

  it("offers this main alone, and says so, when the workers cannot be read", async () => {
    const dialog = await openForm({ nodesFail: true });
    await pickCommand(dialog);
    expect(await within(dialog).findByText("The workers could not be read: the node store is locked. Only this main is offered.")).toBeInTheDocument();
  });

  it("edits only where it runs", async () => {
    open("/schedules", { item: { ...SCHEDULE, on: GPU.id } });
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of analyst:daily-login" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit schedule" });
    await within(dialog).findByText(/^Runs on gpu-box: the worker you named/);
    pickValue("Runs on", "main", dialog);
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Save" })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sentOf("bots schedules edit")).toEqual([["bots", "schedules", "edit", "--on", "main", "--", "analyst", "daily-login"]]));
  });
});

describe("the node of a run", () => {
  it("shows on the runs board where each run ran, the two states of its worker, and its job", async () => {
    open("/schedules/runs", { runs: [RUN, SKIPPED, LOST, HERE] });
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(within(table).getByRole("columnheader", { name: "Node" })).toBeInTheDocument();
    expect(await within(table).findAllByRole("button", { name: "gpu-box worker page" })).toHaveLength(2);
    expect(within(table).getByText("workstation")).toBeInTheDocument();
    expect(within(table).getByText("Skipped: worker not ready")).toBeInTheDocument();
    expect(within(table).getByText("old-laptop: did not answer")).toBeInTheDocument();
    expect(within(table).getByText("Failed: worker lost")).toBeInTheDocument();
    expect(within(table).getByText("LOST")).toBeInTheDocument();
    expect(within(table).getByText(/^Not retried: a command may have side effects\./)).toBeInTheDocument();
    expect(untranslated(table)).toEqual([]);
    expect(sentOf("nodes list")).toHaveLength(1);
    const jobs = within(table).getAllByRole("button", { name: /^Open job / });
    expect(jobs).toHaveLength(2);
    fireEvent.click(jobs[0]!);
    expect(where()).toBe("/jobs/job_sched00001");
  });

  it("opens the worker's page, and the schedule from its name", async () => {
    open("/schedules/runs", { runs: [RUN] });
    fireEvent.click(await screen.findByRole("button", { name: "gpu-box worker page" }));
    expect(where()).toBe(`/workers/${GPU.id}`);
    cleanup();
    open("/schedules/runs", { runs: [RUN] });
    fireEvent.click((await screen.findAllByRole("button", { name: "Open the schedule Daily login" }))[0]!);
    expect(where()).toBe("/schedules?schedule=analyst%3Adaily-login");
  });

  it("says This main and reads no worker while no run names one", async () => {
    open("/schedules/runs", { runs: [HERE] });
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(within(table).getByText("This main")).toBeInTheDocument();
    expect(sentOf("nodes")).toEqual([]);
  });

  it("names a worker by its id on a device that may not list the workers", async () => {
    open("/schedules/runs", { runs: [RUN], remote: true });
    expect(await screen.findByRole("button", { name: `${GPU.id} worker page` })).toBeInTheDocument();
  });
});

describe("the log of a command run", () => {
  const BY_HAND: RunInfo = { ...HERE, log: "logs/analyst/daily-login.4.log", trigger: "manual", actor: "user", due_at: null };
  const openLog = async (run: RunInfo, main: Main = {}) => {
    open("/schedules/runs", { runs: [run], ...main });
    fireEvent.click(await screen.findByRole("button", { name: /^Log of Daily login/ }));
    return screen.findByRole("dialog", { name: "Log of Daily login" });
  };
  const fact = (dialog: HTMLElement, label: string) => within(dialog).getByText(label, { exact: true }).closest("div")?.textContent;

  it("says By hand for a run a person started, and names the main it ran on", async () => {
    const dialog = await openLog(BY_HAND);
    expect(fact(dialog, "Due")).toBe("DueBy hand");
    // The board named no worker, so it read no names: the log reads them when it opens.
    await waitFor(() => expect(fact(dialog, "Node")).toBe("Nodeworkstation"));
    expect(within(dialog).queryByRole("button", { name: /worker page$/ })).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/^Timed out/)).not.toBeInTheDocument();
    expect(untranslated(dialog)).toEqual([]);
  });

  it("says By hand, not the time, for a run a person started that has a due time", async () => {
    const dialog = await openLog({ ...BY_HAND, due_at: "2026-11-23T02:00:00Z" });
    expect(fact(dialog, "Due")).toBe("DueBy hand");
  });

  it("says when a run of the schedule was due, in UTC, and opens the page of the worker it ran on", async () => {
    const dialog = await openLog({ ...RUN, due_at: "2026-11-23T02:00:00Z" });
    expect(fact(dialog, "Due")).toBe("Due2026-11-23 02:00 UTC");
    const worker = await within(dialog).findByRole("button", { name: "gpu-box worker page" });
    expect(fact(dialog, "Node")).toContain("gpu-box");
    fireEvent.click(worker);
    expect(where()).toBe(`/workers/${GPU.id}`);
  });

  it("has the notice of a run its time limit stopped", async () => {
    const dialog = await openLog({ ...BY_HAND, status: "timeout", exit_code: null, duration_ms: 299_600, error: { code: "TIMEOUT", message: "the command ran longer than 300 s" } });
    expect(within(dialog).getByText("Timed out after 5 min.")).toBeInTheDocument();
    expect(within(dialog).getByText("The script and its child processes were stopped.")).toBeInTheDocument();
    expect(untranslated(dialog)).toEqual([]);
  });

  it.each([
    [20_400, "Timed out after 20 s."],
    [1_000, "Timed out after 1 s."],
    [400, "Timed out after 1 s."],
    [59_999, "Timed out after 59 s."],
    [60_000, "Timed out after 1 min."],
    [14_400_000, "Timed out after 240 min."],
  ])("counts %i ms as '%s'", (ms, text) => {
    expect(limitReached(ms)).toBe(text);
    expect(translate(text, "vi")).not.toBe(text);
  });

  it("names the worker by its id, and the main without a name, when the names cannot be read", async () => {
    const dialog = await openLog(RUN, { nodesFail: true });
    expect(await within(dialog).findByRole("button", { name: `${GPU.id} worker page` })).toBeInTheDocument();
    cleanup();
    const here = await openLog(BY_HAND, { nodesFail: true });
    expect(fact(here, "Node")).toBe("NodeThis main");
  });

  it("is the same on the agent's page, whose list has no Node column", async () => {
    install({ runs: [RUN] });
    render(
      <MemoryRouter initialEntries={["/agents/analyst"]}>
        <BotRuns api={createSchedulesApi()} now={() => "2026-12-19T10:00:00Z"} bot="analyst" onOpenSession={() => undefined} onAllRuns={() => undefined} />
        <Probe />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /^Log of Daily login/ }));
    fireEvent.click(await screen.findByRole("button", { name: "gpu-box worker page" }));
    expect(where()).toBe(`/workers/${GPU.id}`);
  });
});

describe("the node of a schedule", () => {
  const openDetail = async (on: string, main: Main = {}) => {
    open("/schedules?schedule=analyst:daily-login", { item: { ...SCHEDULE, on }, ...main });
    await screen.findByRole("heading", { level: 1, name: "Daily login" });
  };

  it("is a link to the worker's page with its state, and no notice while it takes commands", async () => {
    await openDetail(GPU.id);
    const link = await screen.findByRole("button", { name: "gpu-box worker page" });
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.queryByText(/Runs are skipped/)).not.toBeInTheDocument();
    // Only the worker it names is asked.
    expect(sentOf("nodes ready n_")).toEqual([["nodes", "ready", GPU.id]]);
    fireEvent.click(link);
    expect(where()).toBe(`/workers/${GPU.id}`);
  });

  it("says that the runs are skipped, with the line for the worker's console when it takes no commands", async () => {
    await openDetail(MUTE.id);
    expect(await screen.findByText("mute-box does not accept commands. Runs are skipped: worker not ready (does not accept commands).")).toBeInTheDocument();
    expect(screen.getByText("vth serve --node --accept-commands")).toBeInTheDocument();
    expect(untranslated(document.body)).toEqual([]);
    cleanup();
    await openDetail(LAPTOP.id);
    expect(await screen.findByText("old-laptop is offline. Runs are skipped: worker not ready (offline).")).toBeInTheDocument();
    expect(screen.queryByText("vth serve --node --accept-commands")).not.toBeInTheDocument();
    expect(untranslated(document.body)).toEqual([]);
    cleanup();
    await openDetail("n_unknown00000009");
    expect(await screen.findByText("n_unknown00000009 is not a paired worker. Runs are skipped: worker not ready.")).toBeInTheDocument();
  });

  it("claims nothing on a device that may not list the workers", async () => {
    await openDetail(GPU.id, { remote: true });
    expect(await screen.findByRole("button", { name: `${GPU.id} worker page` })).toBeInTheDocument();
    expect(screen.queryByText(/Runs are skipped/)).not.toBeInTheDocument();
  });
});
