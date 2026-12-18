import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { pickValue, selectControl } from "../src/design/primitives/testing";
import { Schedules } from "../src/pages/Schedules";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";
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

function renderPage(initial = "/agents/schedules", options: Options = {}) {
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
    renderPage("/agents/schedules", { answer: (argv) => (starts(argv, "bots", "schedules", "list") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(fixtureAnswer(argv, {})), 50)) : undefined) });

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

  it("keeps the bot and status filters in the address, and leaves a default out", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    expect(listCalls()).toEqual([["bots", "schedules", "list"]]);
    expect(screen.getByTestId("location")).toHaveTextContent("/agents/schedules");
    expect(screen.getByTestId("location").textContent).toBe("/agents/schedules");

    pickValue("Bot", "scout");
    await waitFor(() => expect(listCalls().at(-1)).toEqual(["bots", "schedules", "list", "--", "scout"]));
    expect(screen.getByTestId("location").textContent).toBe("/agents/schedules?bot=scout");

    pickValue("State", "paused");
    await waitFor(() => expect(listCalls().at(-1)).toEqual(["bots", "schedules", "list", "--status", "paused", "--", "scout"]));
    expect(screen.getByTestId("location").textContent).toBe("/agents/schedules?bot=scout&status=paused");

    pickValue("State", "all");
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/agents/schedules?bot=scout"));
  });

  it("reads the filters from the address", async () => {
    renderPage("/agents/schedules?bot=scout&status=paused");
    await screen.findByRole("table", { name: "Schedules" });
    expect(listCalls()[0]).toEqual(["bots", "schedules", "list", "--status", "paused", "--", "scout"]);
  });

  it("keeps the rows on a second read and says Updating when it is slow; a quick one says nothing", async () => {
    renderPage("/agents/schedules", { slowList: 700 });
    await screen.findByRole("table", { name: "Schedules" });

    pickValue("Bot", "analyst");
    // The old rows stay while the answer is on the way.
    expect(screen.getByRole("table", { name: "Schedules" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the schedules")).not.toBeInTheDocument();
    expect(await screen.findByText("Updating", {}, { timeout: 1500 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Updating")).not.toBeInTheDocument(), { timeout: 2000 });
    expect(screen.getByRole("table", { name: "Schedules" })).toBeInTheDocument();
  });

  it("sends one bots schedules run for a double press on Run now", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    const button = screen.getAllByRole("button", { name: "Run now Morning report" })[0]!;

    fireEvent.click(button);
    fireEvent.click(button);

    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]).toEqual(["bots", "schedules", "run", "--", "analyst", "morning-report"]);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Run now Morning report" })[0]).not.toBeDisabled());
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

    renderPage("/agents/schedules", { scheduler: { enabled: false, running: true } });
    expect(await screen.findByText("All schedules are paused.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Resume all" })[0]!);
    const confirm = await screen.findByRole("dialog", { name: "Resume all schedules?" });
    expect(within(confirm).getByText("Fire times missed while paused follow each schedule's missed-run rule.")).toBeInTheDocument();
    fireEvent.click(within(confirm).getByRole("button", { name: "Resume all" }));
    await waitFor(() => expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "resume", "--all"]));
  });

  it("says when no scheduler is running", async () => {
    renderPage("/agents/schedules", { scheduler: { enabled: true, running: false } });
    expect(await screen.findByText("No scheduler is running, so schedules do not fire.")).toBeInTheDocument();
    expect(screen.getByText("Start vth serve or run vth bots schedules daemon on this computer.")).toBeInTheDocument();
  });

  it("shows the empty text, and an error with Try again", async () => {
    renderPage("/agents/schedules", { items: [] });
    expect(await screen.findByText("No schedules yet")).toBeInTheDocument();
    cleanup();

    let failing = true;
    renderPage("/agents/schedules", {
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
    renderPage("/agents/schedules?schedule=scout/hourly-scan");
    expect(screen.getByLabelText("Loading the schedule")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 1, name: "Hourly scan" })).toBeInTheDocument();
    expect(callsOf("bots", "schedules", "show").map((call) => call.argv)).toContainEqual(["bots", "schedules", "show", "--", "scout", "hourly-scan"]);
    expect(callsOf("bots", "schedules", "runs").map((call) => call.argv)).toContainEqual(["bots", "schedules", "runs", "--limit", "20", "--", "scout", "hourly-scan"]);
    expect(await screen.findByText("A new one each run")).toBeInTheDocument();
    expect(screen.getByText("Harness")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Open chat/ }).length).toBeGreaterThan(0);
  });

  it("says the time zone once when the words of the trigger already carry it", async () => {
    renderPage("/agents/schedules?schedule=analyst/weekly-digest");
    await screen.findByRole("heading", { level: 1, name: "Weekly digest" });
    expect(await screen.findAllByText("Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)")).not.toHaveLength(0);
    expect(screen.queryByText(/\(Asia\/Ho_Chi_Minh\) \(Asia\/Ho_Chi_Minh\)/)).not.toBeInTheDocument();
  });

  it("opens the chat of a run at /chat?session=<id>", async () => {
    renderPage("/agents/schedules?schedule=scout/hourly-scan");
    const open = (await screen.findAllByRole("button", { name: /Open chat/ }))[0]!;
    fireEvent.click(open);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/chat?session=s_1b2c3d4e"));
  });

  it("deletes a schedule after the question, and goes back to the list", async () => {
    renderPage("/agents/schedules?schedule=scout/hourly-scan");
    await screen.findByRole("heading", { level: 1, name: "Hourly scan" });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete schedule Hourly scan?" });
    expect(within(dialog).getByText("Its run history stays.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete schedule" }));
    await waitFor(() => expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "delete", "--", "scout", "hourly-scan"]));
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/agents/schedules"));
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
    pickValue("Bot", "analyst", dialog);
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
    pickValue("Bot", "analyst", dialog);
    expect(within(dialog).getByText("At least 5 minutes.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText("Every"), { target: { value: "5" } });
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Create" })).not.toBeDisabled());
    expect(callsOf("bots", "schedules", "add")).toHaveLength(0);
  });

  it("shows a refused trigger under the picker and keeps Create off", async () => {
    renderPage("/agents/schedules", {
      answer: (argv) => (starts(argv, "bots", "schedules", "preview") ? fail("SCHEDULE_INVALID", "the day of the month is not in every month") : undefined),
    });
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
    const dialog = await screen.findByRole("dialog", { name: "New schedule" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Bills" } });
    fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Pay." } });
    pickValue("Bot", "analyst", dialog);
    fireEvent.change(within(dialog).getByLabelText("Time zone"), { target: { value: "UTC" } });
    expect(await within(dialog).findAllByText("the day of the month is not in every month")).not.toHaveLength(0);
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("shows a cron trigger by its words, with no editor, and keeps it when only the name changes", async () => {
    renderPage();
    await screen.findByRole("table", { name: "Schedules" });
    fireEvent.click(screen.getByRole("button", { name: "Edit Morning report" }));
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
    fireEvent.click(screen.getByRole("button", { name: "Edit Morning report" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit schedule" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Change" }));
    expect(within(dialog).getByRole("radiogroup", { name: "When" })).toBeInTheDocument();
    expect(selectControl("Repeats", dialog)).toBeInTheDocument();
  });
});
