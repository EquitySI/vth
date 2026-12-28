import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { pickValue, selectControl } from "../src/design/primitives/testing";
import { Schedules } from "../src/pages/Schedules";
import type { BotCommandInfo } from "../src/api/bot-commands";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { missing, textsOf } from "./i18n-words";
import {
  FIXTURE_RUN,
  FIXTURE_SCHEDULE_DELETE,
  FIXTURE_SCHEDULE_DETAIL,
  FIXTURE_SCHEDULE_HOURLY,
  FIXTURE_SCHEDULE_MORNING,
  FIXTURE_SCHEDULE_PREVIEW,
  FIXTURE_SCHEDULE_REPEAT,
  FIXTURE_SCHEDULE_STATE_ALL,
  FIXTURE_SCHEDULES_RUNS,
} from "./fixtures/schedules";
import type { ScheduleDetail, ScheduleInfo, SchedulerBrief } from "../src/api/schedules-types";

// The schedules page (Spec 16 section 18.23): the design's list over the calls of `api/schedules.ts`, on fixtures.

const ok = <T,>(data: T, schema = "vt.ok.v1"): Envelope => ({ ok: true, schema, data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const HELPER: ScheduleInfo = { ...FIXTURE_SCHEDULE_HOURLY, bot_id: "helper", id: "helper-scan", name: "Helper scan", last_run: null, recent_runs: [] };
const SCHEDULES = [FIXTURE_SCHEDULE_MORNING, FIXTURE_SCHEDULE_HOURLY, FIXTURE_SCHEDULE_REPEAT, HELPER];

interface Options {
  items?: ScheduleInfo[];
  scheduler?: SchedulerBrief;
  /** Answers a call itself; return undefined to fall through to the fixtures. */
  answer?: (argv: string[], stdin?: string) => Envelope | Promise<Envelope> | undefined;
  /** How long a call of `bots schedules list` takes after the first. */
  slowList?: number;
}

const seen: { argv: string[]; stdin?: string }[] = [];
const streams: string[][] = [];

function fixtureAnswer(argv: string[], options: Options): Envelope {
  const items = options.items ?? SCHEDULES;
  if (starts(argv, "bots", "schedules", "list")) {
    const botIndex = argv.indexOf("--");
    const status = argv.indexOf("--status");
    const filtered = items
      .filter((item) => botIndex === -1 || item.bot_id === argv[botIndex + 1])
      .filter((item) => status === -1 || item.status === argv[status + 1]);
    return ok({ items: filtered, total: filtered.length, scheduler: options.scheduler ?? { enabled: true, running: true } });
  }
  if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
  if (starts(argv, "bots", "schedules", "show")) {
    const found = items.find((item) => item.bot_id === argv[4] && item.id === argv[5]) ?? FIXTURE_SCHEDULE_DETAIL;
    return ok({ ...found, next_runs: FIXTURE_SCHEDULE_DETAIL.next_runs } satisfies ScheduleDetail);
  }
  if (starts(argv, "bots", "schedules", "runs")) return ok(FIXTURE_SCHEDULES_RUNS);
  if (starts(argv, "bots", "schedules", "preview")) return ok(FIXTURE_SCHEDULE_PREVIEW);
  if (starts(argv, "bots", "schedules", "pause") && argv.includes("--all")) return ok({ ...FIXTURE_SCHEDULE_STATE_ALL, scheduler_enabled: false });
  if (starts(argv, "bots", "schedules", "resume") && argv.includes("--all")) return ok(FIXTURE_SCHEDULE_STATE_ALL);
  if (starts(argv, "bots", "schedules", "pause") || starts(argv, "bots", "schedules", "resume")) {
    const found = items.find((item) => item.bot_id === argv[4] && item.id === argv[5]) ?? FIXTURE_SCHEDULE_MORNING;
    return ok({ scope: "one", schedule: { ...found, next_runs: [] }, scheduler_enabled: true });
  }
  if (starts(argv, "bots", "schedules", "delete")) return ok(FIXTURE_SCHEDULE_DELETE);
  if (starts(argv, "bots", "schedules", "add") || starts(argv, "bots", "schedules", "edit")) {
    return ok({ ...FIXTURE_SCHEDULE_DETAIL, ...FIXTURE_SCHEDULE_REPEAT, next_runs: FIXTURE_SCHEDULE_DETAIL.next_runs, saved: true });
  }
  if (starts(argv, "chat", "harnesses")) return ok({ items: [{ name: "claude", display_name: "Claude", status: "ready" }] });
  return ok({});
}

let listCount = 0;
function transport(options: Options = {}): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      const own = options.answer?.(argv, stdin);
      if (own !== undefined) return own;
      if (starts(argv, "bots", "schedules", "list")) {
        listCount += 1;
        if (listCount > 1 && options.slowList) await new Promise((resolve) => setTimeout(resolve, options.slowList));
      }
      return fixtureAnswer(argv, options);
    },
    stream(argv, _onEvent) {
      streams.push(argv);
      return { cancel() {}, done: Promise.resolve(ok(FIXTURE_RUN)) };
    },
  };
}

function Probe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function renderPage(initial = "/schedules", options: Options = {}) {
  listCount = 0;
  setTransport(transport(options));
  return render(
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <MemoryRouter initialEntries={[initial]}>
        <Schedules />
        <Probe />
      </MemoryRouter>
    </DeviceProvider>,
  );
}

/** Edit from a row's menu. */
function editRow(key: string) {
  fireEvent.click(screen.getByRole("button", { name: `Actions of ${key}` }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Edit" }));
}

/** Turn a filter on from the toolbar's one Filter menu. */
function filterBy(option: string) {
  fireEvent.click(screen.getByRole("button", { name: /^Filter/ }));
  fireEvent.click(screen.getByRole("menuitemcheckbox", { name: option }));
}

const listCalls = () => seen.filter((call) => starts(call.argv, "bots", "schedules", "list")).map((call) => call.argv);
const callsOf = (...prefix: string[]) => seen.filter((call) => starts(call.argv, ...prefix));

afterEach(() => {
  cleanup();
  seen.length = 0;
  streams.length = 0;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the schedules page", () => {
  it("draws its loading parts with their names on the first read, then the rows", async () => {
    renderPage("/schedules", { answer: (argv) => (starts(argv, "bots", "schedules", "list") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 50)) : undefined) });

    const part = screen.getByLabelText("Loading the schedules");
    expect(part).toHaveAttribute("role", "status");
    expect(part).toHaveAttribute("data-shape", "table");
    expect(await screen.findByRole("table", { name: "Schedules" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the schedules")).not.toBeInTheDocument();
  });

  it("lists each schedule in words, with its next run, last run and the strip of its latest runs", async () => {
    renderPage();
    const table = await screen.findByRole("table", { name: "Schedules" });

    expect(within(table).getByText("Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)")).toBeInTheDocument();
    expect(within(table).getAllByText("Every hour").length).toBeGreaterThan(0);
    // The strip: oldest first, with the words of the newest and a hidden list of them all.
    expect(within(table).getByText(/Latest runs, oldest first: Failed, Skipped, OK/)).toBeInTheDocument();
    expect(within(table).getAllByText("Analyst").length).toBeGreaterThan(0);
    // No schedule has a session of its own and the page offers none.
    expect(screen.queryByText(/reuse/i)).not.toBeInTheDocument();
  });

  it("keeps the agent and state filters in the address as chips, and leaves a default out", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    expect(listCalls()).toEqual([["bots", "schedules", "list"]]);
    expect(screen.getByTestId("location").textContent).toBe("/schedules");
    expect(screen.getByRole("toolbar", { name: "Filter the schedules" })).toHaveTextContent("4 schedules");

    filterBy("Scout");
    await waitFor(() => expect(listCalls().at(-1)).toEqual(["bots", "schedules", "list", "--", "scout"]));
    expect(screen.getByTestId("location").textContent).toBe("/schedules?bot=scout");

    filterBy("Paused");
    await waitFor(() => expect(listCalls().at(-1)).toEqual(["bots", "schedules", "list", "--status", "paused", "--", "scout"]));
    expect(screen.getByTestId("location").textContent).toBe("/schedules?bot=scout&state=paused");

    fireEvent.click(screen.getByRole("button", { name: "State: Paused, remove filter" }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/schedules?bot=scout"));
  });

  it("reads the filters from the address, and the status key of an older link", async () => {
    renderPage("/schedules?bot=scout&state=paused");
    await screen.findByRole("table", { name: "Schedules" });
    expect(listCalls()[0]).toEqual(["bots", "schedules", "list", "--status", "paused", "--", "scout"]);
    cleanup();
    seen.length = 0;
    renderPage("/schedules?bot=scout&status=paused");
    await screen.findByRole("table", { name: "Schedules" });
    expect(listCalls()[0]).toEqual(["bots", "schedules", "list", "--status", "paused", "--", "scout"]);
    filterBy("Done");
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/schedules?bot=scout&state=done"));
  });

  it("has Columns, the State chip of each row and the total under the table", async () => {
    renderPage();
    const table = await screen.findByRole("table", { name: "Schedules" });
    expect(screen.getByRole("button", { name: "Columns" })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "State" })).toBeInTheDocument();
    expect(within(table).getAllByText("Active").length).toBeGreaterThan(0);
    expect(screen.getByRole("group", { name: "Pages" })).toHaveTextContent("4");
  });

  it("offers Run now, Edit and Copy id in each row's menu, and copies <agent>:<name>", async () => {
    const write = vi.fn(async () => undefined);
    Object.defineProperty(window.navigator, "clipboard", { value: { writeText: write }, configurable: true });
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of analyst:morning-report" }));
    const items = screen.getAllByRole("menuitem").map((item) => item.textContent);
    expect(items).toEqual(["OpenEnter", "Run now", "Edit", "Copy id"]);
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy id" }));
    expect(write).toHaveBeenCalledWith("analyst:morning-report");
  });

  it("keeps the rows on a second read and says Updating when it is slow; a quick one says nothing", async () => {
    renderPage("/schedules", { slowList: 700 });
    await screen.findByRole("table", { name: "Schedules" });

    filterBy("Analyst");
    // The old rows stay while the answer is on the way.
    expect(screen.getByRole("table", { name: "Schedules" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the schedules")).not.toBeInTheDocument();
    expect(await screen.findByText("Updating", {}, { timeout: 1500 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Updating")).not.toBeInTheDocument(), { timeout: 2000 });
    expect(screen.getByRole("table", { name: "Schedules" })).toBeInTheDocument();
  });

  it("sends one bots schedules run from the row menu", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    const actions = () => screen.getByRole("button", { name: "Actions of analyst:morning-report" });

    fireEvent.click(actions());
    fireEvent.click(screen.getByRole("menuitem", { name: "Run now" }));

    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]).toEqual(["bots", "schedules", "run", "--", "analyst", "morning-report"]);
    expect(streams).toHaveLength(1);
  });

  it("pauses and resumes with the row's switch, which asks nothing", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });

    fireEvent.click(screen.getByRole("switch", { name: "Morning report is on" }));
    await waitFor(() => expect(callsOf("bots", "schedules", "pause").map((call) => call.argv)).toContainEqual(["bots", "schedules", "pause", "--", "analyst", "morning-report"]));

    fireEvent.click(screen.getByRole("switch", { name: "Hourly scan is on" }));
    await waitFor(() => expect(callsOf("bots", "schedules", "resume").map((call) => call.argv)).toContainEqual(["bots", "schedules", "resume", "--", "scout", "hourly-scan"]));
  });

  it("is one stop of the Tab key: a switch of a row that is not current is reached with the arrow keys", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    const stops = screen.getAllByRole("switch").map((one) => one.tabIndex);
    expect(stops.length).toBeGreaterThan(1);
    expect(stops.filter((tab) => tab === 0).length).toBeLessThanOrEqual(1);
    expect(stops).toContain(-1);
  });

  it("asks before it pauses every schedule and before it resumes them", async () => {
    const view = renderPage();
    await screen.findByRole("table", { name: "Schedules" });

    fireEvent.click(screen.getByRole("button", { name: "Pause all" }));
    const dialog = await screen.findByRole("dialog", { name: "Pause every schedule?" });
    expect(within(dialog).getByText("Nothing fires until you resume. Runs that are going finish.")).toBeInTheDocument();
    expect(callsOf("bots", "schedules", "pause")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Pause all" }));
    await waitFor(() => expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "pause", "--all"]));
    view.unmount();

    renderPage("/schedules", { scheduler: { enabled: false, running: true } });
    expect(await screen.findByText("All schedules are paused.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Resume all" })[0]!);
    const confirm = await screen.findByRole("dialog", { name: "Resume all schedules?" });
    expect(within(confirm).getByText("Fire times missed while paused follow each schedule's missed-run rule.")).toBeInTheDocument();
    fireEvent.click(within(confirm).getByRole("button", { name: "Resume all" }));
    await waitFor(() => expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "resume", "--all"]));
  });

  it("says when no scheduler is running", async () => {
    renderPage("/schedules", { scheduler: { enabled: true, running: false } });
    expect(await screen.findByText("No scheduler is running, so schedules do not fire.")).toBeInTheDocument();
    expect(screen.getByText("Start vth serve or run vth bots schedules daemon on this computer.")).toBeInTheDocument();
  });

  it("shows the empty text, and an error with Try again", async () => {
    renderPage("/schedules", { items: [] });
    expect(await screen.findByText("No schedules yet")).toBeInTheDocument();
    cleanup();

    let failing = true;
    renderPage("/schedules", {
      answer: (argv) => {
        if (starts(argv, "bots", "schedules", "list") && failing) {
          failing = false;
          return fail("SCHEDULE_INVALID", "the schedules cannot be read");
        }
        return undefined;
      },
    });
    expect(await screen.findByText("the schedules cannot be read")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Schedules" })).toBeInTheDocument();
  });

  it("opens one schedule from its address: the words, the next runs, the runs with their chat", async () => {
    renderPage("/schedules?schedule=scout:hourly-scan");
    expect(screen.getByLabelText("Loading the schedule")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 1, name: "Hourly scan" })).toBeInTheDocument();
    expect(callsOf("bots", "schedules", "show").map((call) => call.argv)).toContainEqual(["bots", "schedules", "show", "--", "scout", "hourly-scan"]);
    expect(callsOf("bots", "schedules", "runs").map((call) => call.argv)).toContainEqual(["bots", "schedules", "runs", "--limit", "20", "--", "scout", "hourly-scan"]);
    expect(await screen.findByText("A new one each run")).toBeInTheDocument();
    expect(screen.getByText("Harness")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Open chat/ }).length).toBeGreaterThan(0);
  });

  it("opens a schedule from the <bot>/<id> key of an older link", async () => {
    renderPage("/schedules?schedule=scout/hourly-scan");
    expect(await screen.findByRole("heading", { level: 1, name: "Hourly scan" })).toBeInTheDocument();
    expect(callsOf("bots", "schedules", "show").map((call) => call.argv)).toContainEqual(["bots", "schedules", "show", "--", "scout", "hourly-scan"]);
  });

  it("opens a schedule from its row at <agent>:<name>, keeping the filters", async () => {
    renderPage("/schedules?bot=scout");
    const table = await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(within(table).getByRole("button", { name: "Open Hourly scan" }));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/schedules?schedule=scout:hourly-scan&bot=scout"));
  });

  it("says the time zone once when the words of the trigger already carry it", async () => {
    renderPage("/schedules?schedule=analyst/weekly-digest");
    await screen.findByRole("heading", { level: 1, name: "Weekly digest" });
    expect(await screen.findAllByText("Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)")).not.toHaveLength(0);
    expect(screen.queryByText(/\(Asia\/Ho_Chi_Minh\) \(Asia\/Ho_Chi_Minh\)/)).not.toBeInTheDocument();
  });

  it("opens the chat of a run at /chat?session=<id>", async () => {
    renderPage("/schedules?schedule=scout/hourly-scan");
    const open = (await screen.findAllByRole("button", { name: /Open chat/ }))[0]!;
    fireEvent.click(open);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/chat?session=s_1b2c3d4e"));
  });

  it("deletes a schedule after the question, and goes back to the list", async () => {
    renderPage("/schedules?schedule=scout/hourly-scan");
    await screen.findByRole("heading", { level: 1, name: "Hourly scan" });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete schedule Hourly scan?" });
    expect(within(dialog).getByText("Its run history stays.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete schedule" }));
    await waitFor(() => expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "delete", "--", "scout", "hourly-scan"]));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/schedules"));
  });
});

describe("the schedule form", () => {
  const open = async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
    return screen.findByRole("dialog", { name: "New schedule" });
  };

  it("asks for no id and offers Once, Every and Repeats, never an expression", async () => {
    const dialog = await open();

    expect(within(dialog).queryByLabelText(/id/i)).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/cron/i)).not.toBeInTheDocument();
    const kinds = within(dialog).getByRole("radiogroup", { name: "When" });
    expect(within(kinds).getAllByRole("radio").map((radio) => radio.textContent)).toEqual(["Once", "Every", "Repeats"]);
  });

  it("builds --repeat weekly --time 09:00 --days mon,wed and sends no id", async () => {
    const dialog = await open();
    pickValue("Agent", "analyst", dialog);
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Weekly digest" } });
    fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Write the digest of the week." } });
    pickValue("Repeats", "weekly", dialog);
    fireEvent.change(within(dialog).getByLabelText("Time"), { target: { value: "09:00" } });
    fireEvent.change(within(dialog).getByLabelText("Time zone"), { target: { value: "Asia/Ho_Chi_Minh" } });
    // Monday is on from the start; Wednesday joins it.
    fireEvent.click(within(dialog).getByLabelText("Wed"));

    // The next runs show under the trigger, asked for with the same options.
    await waitFor(() => expect(callsOf("bots", "schedules", "preview").at(-1)?.argv).toEqual([
      "bots", "schedules", "preview", "--repeat", "weekly", "--time", "09:00", "--days", "mon,wed", "--tz", "Asia/Ho_Chi_Minh", "--count", "5",
    ]));
    expect(await within(dialog).findByText("Next runs: Every weekday at 09:00 (Asia/Ho_Chi_Minh)")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(callsOf("bots", "schedules", "add")).toHaveLength(1));
    const add = callsOf("bots", "schedules", "add")[0]!;
    expect(add.argv).toEqual([
      "bots", "schedules", "add", "--name", "Weekly digest",
      "--repeat", "weekly", "--time", "09:00", "--days", "mon,wed", "--tz", "Asia/Ho_Chi_Minh",
      "--", "analyst", "-",
    ]);
    expect(add.stdin).toBe("Write the digest of the week.");
    expect(add.argv.some((part) => part.includes("session"))).toBe(false);
  });

  it("keeps Create off for an interval under 5 minutes, and sends nothing", async () => {
    const dialog = await open();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Every" }));
    fireEvent.change(within(dialog).getByLabelText("Every"), { target: { value: "2" } });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Quick" } });
    fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Go." } });
    pickValue("Agent", "analyst", dialog);
    expect(within(dialog).getByText("At least 5 minutes.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText("Every"), { target: { value: "5" } });
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Create" })).not.toBeDisabled());
    expect(callsOf("bots", "schedules", "add")).toHaveLength(0);
  });

  it("shows a refused trigger under the picker and keeps Create off", async () => {
    renderPage("/schedules", {
      answer: (argv) => (starts(argv, "bots", "schedules", "preview") ? fail("SCHEDULE_INVALID", "the day of the month is not in every month") : undefined),
    });
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog", { name: "New schedule" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Bills" } });
    fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Pay." } });
    pickValue("Agent", "analyst", dialog);
    fireEvent.change(within(dialog).getByLabelText("Time zone"), { target: { value: "UTC" } });
    expect(await within(dialog).findAllByText("the day of the month is not in every month")).not.toHaveLength(0);
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("shows a cron trigger by its words, with no editor, and keeps it when only the name changes", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    editRow("analyst:morning-report");
    const dialog = await screen.findByRole("dialog", { name: "Edit schedule" });

    expect(within(dialog).getByText("Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)")).toBeInTheDocument();
    expect(within(dialog).getByText(/Set at the terminal/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("textbox", { name: /cron|expression/i })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("radiogroup", { name: "When" })).not.toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Morning digest" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsOf("bots", "schedules", "edit")).toHaveLength(1));
    expect(callsOf("bots", "schedules", "edit")[0]!.argv).toEqual(["bots", "schedules", "edit", "--name", "Morning digest", "--", "analyst", "morning-report"]);
  });

  it("lets Change pick another kind for a cron trigger", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    editRow("analyst:morning-report");
    const dialog = await screen.findByRole("dialog", { name: "Edit schedule" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Change" }));
    expect(within(dialog).getByRole("radiogroup", { name: "When" })).toBeInTheDocument();
    expect(selectControl("Repeats", dialog)).toBeInTheDocument();
  });
});

describe("a command schedule", () => {
  const LOGIN: BotCommandInfo = {
    bot_id: "analyst", name: "login", program: "/usr/bin/python3", args: ["/srv/login.py"], cwd: null, files: ["/usr/bin/python3", "/srv/login.py"],
    timeout_seconds: 120, env: [], secret_env: ["API_KEY"], secret_out: [], registered_at: "2026-12-21T05:00:00Z", state: "ok", problem: null,
  };
  const SCHEDULE: ScheduleInfo = { ...FIXTURE_SCHEDULE_REPEAT, id: "daily-login", name: "Daily login", kind: "command", command: "login", prompt: null };
  const RUN = { ...FIXTURE_RUN, bot_id: "analyst", schedule_id: "daily-login", run_id: "daily-login.1", kind: "command" as const, session_id: null, exit_code: 3, log: "logs/analyst/daily-login.1.log", error: { code: "SCHEDULE_FAILED", message: "command 'login' exited with code 3; see its run log" } };

  /** The texts with no Vietnamese, less the fixtures' own words and the address the probe shows. */
  const DATA = ["Daily login", "login", "Analyst", "Asia/Ho_Chi_Minh", RUN.error.message];
  const untranslated = (root: ParentNode) => missing(textsOf(root)).filter((text) => !DATA.includes(text) && !text.startsWith("/schedules"));

  /** The PC's answers with these registered commands and stored secrets. */
  const pc = (commands: BotCommandInfo[] | Envelope, secrets: string[] = ["API_KEY"]): Options => ({
    items: [SCHEDULE],
    answer: (argv) => {
      if (starts(argv, "bots", "commands", "list")) return Array.isArray(commands) ? ok({ bot_id: "analyst", items: commands, total: commands.length }) : commands;
      if (starts(argv, "bots", "secrets", "list")) return ok({ bot_id: "analyst", names: secrets, total: secrets.length });
      if (starts(argv, "bots", "schedules", "runs")) return ok({ bot_id: "analyst", schedule_id: "daily-login", items: [RUN], total: 1 });
      if (starts(argv, "bots", "schedules", "log")) return ok({ bot_id: "analyst", run_id: "daily-login.1", schedule_id: "daily-login", status: "failed", exit_code: 3, lines: ["key [secret]", "refused"], tail: 200 });
      return undefined;
    },
  });
  const openDetail = async (options: Options) => {
    renderPage("/schedules?schedule=analyst:daily-login", options);
    await screen.findByRole("heading", { level: 1, name: "Daily login" });
  };
  const openForm = async (options: Options) => {
    renderPage("/schedules", options);
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog", { name: "New schedule" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Daily login" } });
    fireEvent.click(within(dialog).getByRole("radio", { name: "Command" }));
    return dialog;
  };

  it("shows its command in place of the task, and that the pinned files match", async () => {
    await openDetail(pc([LOGIN]));
    expect(screen.getByRole("heading", { level: 2, name: "Command" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2, name: "Task" })).not.toBeInTheDocument();
    expect(screen.queryByText("Harness")).not.toBeInTheDocument();
    expect(screen.getByText("Matches")).toBeInTheDocument();
    expect(screen.getByText("All match")).toBeInTheDocument();
    expect(screen.getByText("2 min")).toBeInTheDocument();
    expect(screen.queryByText("COMMAND_CHANGED")).not.toBeInTheDocument();
    expect(untranslated(document.body)).toEqual([]);
  });

  it("says that the script changed, with the line that registers it again", async () => {
    await openDetail(pc([{ ...LOGIN, state: "changed", problem: "/srv/login.py changed since it was registered" }]));
    expect(screen.getByText("The script changed")).toBeInTheDocument();
    expect(screen.getByText("COMMAND_CHANGED")).toBeInTheDocument();
    expect(screen.getByText("Changed")).toBeInTheDocument();
    expect(screen.getByText(/^vth bots commands add analyst login .*--replace$/)).toBeInTheDocument();
  });

  it("says which secret is not set, with the line that stores it and no field for it", async () => {
    await openDetail(pc([LOGIN], []));
    expect(screen.getByText("SECRET_MISSING")).toBeInTheDocument();
    expect(screen.getByText("vth bots secrets set analyst API_KEY")).toBeInTheDocument();
    expect(screen.getByText("Not set")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("says that a command is gone, and does not say so when the list cannot be read", async () => {
    await openDetail(pc([]));
    expect(screen.getByText("COMMAND_NOT_FOUND")).toBeInTheDocument();
    expect(screen.getByText("Not registered")).toBeInTheDocument();
    cleanup();
    await openDetail(pc(fail("COMMAND_INVALID", "the commands file cannot be read")));
    expect(screen.getByText("the commands file cannot be read")).toBeInTheDocument();
    expect(screen.queryByText("Not registered")).not.toBeInTheDocument();
    expect(screen.queryByText("COMMAND_NOT_FOUND")).not.toBeInTheDocument();
  });

  it("gives a run its exit code and its log, and no chat", async () => {
    await openDetail(pc([LOGIN]));
    const table = await screen.findByRole("table", { name: "Runs" });
    expect(within(table).getByRole("columnheader", { name: "Exit" })).toBeInTheDocument();
    expect(within(table).getByText("3")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Open chat/ })).not.toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: /^Log of Daily login/ }));
    const viewer = await screen.findByRole("dialog", { name: "Log of Daily login" });
    expect(await within(viewer).findByText("refused")).toBeInTheDocument();
    expect(within(viewer).getByText("Secret values are removed from logs.")).toBeInTheDocument();
    expect(untranslated(viewer)).toEqual([]);
  });

  it("is made with a picked command and no prompt", async () => {
    const dialog = await openForm(pc([LOGIN]));
    expect(within(dialog).queryByLabelText("Task")).not.toBeInTheDocument();
    expect(within(dialog).getByText("Pick the agent first: its registered commands show here.")).toBeInTheDocument();
    pickValue("Agent", "analyst", dialog);
    await waitFor(() => expect(selectControl("Command", dialog)).toBeInTheDocument());
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    pickValue("Command", "login", dialog);
    expect(untranslated(dialog)).toEqual([]);
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Create" })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(callsOf("bots", "schedules", "add")).toHaveLength(1));
    const add = callsOf("bots", "schedules", "add")[0]!;
    expect(add.argv.slice(0, 7)).toEqual(["bots", "schedules", "add", "--name", "Daily login", "--command", "login"]);
    expect(add.argv.slice(-2)).toEqual(["--", "analyst"]);
    expect(add.stdin).toBeUndefined();
  });

  it("shows the terminal line when the agent has no command, and finds the new one with Check again", async () => {
    const commands: BotCommandInfo[] = [];
    const dialog = await openForm(pc(commands));
    pickValue("Agent", "analyst", dialog);
    expect(await within(dialog).findByText("No command is registered for Analyst")).toBeInTheDocument();
    expect(within(dialog).getByText(/^vth bots commands add analyst my-script /)).toBeInTheDocument();
    expect(within(dialog).getByText("Register a command on your terminal first.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    expect(untranslated(dialog)).toEqual([]);
    commands.push(LOGIN);
    fireEvent.click(within(dialog).getByRole("button", { name: "Check again" }));
    await waitFor(() => expect(selectControl("Command", dialog)).toBeInTheDocument());
  });

  it("edits only the command, and does not offer another kind", async () => {
    renderPage("/schedules", pc([LOGIN, { ...LOGIN, name: "other" }]));
    await screen.findByRole("table", { name: "Schedules" });
    editRow("analyst:daily-login");
    const dialog = await screen.findByRole("dialog", { name: "Edit schedule" });
    expect(within(dialog).queryByRole("radiogroup", { name: "What runs" })).not.toBeInTheDocument();
    await waitFor(() => expect(selectControl("Command", dialog)).toBeInTheDocument());
    pickValue("Command", "other", dialog);
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Save" })).toBeEnabled());
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsOf("bots", "schedules", "edit").map((call) => call.argv)).toEqual([["bots", "schedules", "edit", "--command", "other", "--", "analyst", "daily-login"]]));
  });
});
