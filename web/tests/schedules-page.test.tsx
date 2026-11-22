import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { formatLocalTime } from "../src/components/schedules/TriggerPicker";
import { Bots } from "../src/pages/Bots";
import { Schedules } from "../src/pages/Schedules";
import { FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST } from "./fixtures/bots";
import {
  FIXTURE_SCHEDULE_DELETE,
  FIXTURE_SCHEDULE_DETAIL,
  FIXTURE_SCHEDULE_HOURLY,
  FIXTURE_SCHEDULE_MORNING,
  FIXTURE_SCHEDULE_PREVIEW,
  FIXTURE_SCHEDULE_STATE_ALL,
  FIXTURE_SCHEDULES_RUNS,
  FIXTURE_SCHEDULER_CONFIG,
  FIXTURE_SCHEDULER_STATUS,
} from "./fixtures/schedules";
import type { ScheduleInfo, SchedulerBrief } from "../src/api/schedules-types";

const ok = <T,>(data: T, schema = "vt.ok.v1"): Envelope => ({ ok: true, schema, data });
const fail = (code: string, message: string): Envelope => ({
  ok: false,
  schema: "vt.error.v1",
  error: { code, message },
});

const starts = (argv: string[], ...prefix: string[]) =>
  prefix.every((part, index) => argv[index] === part);

const HELPER_SCHEDULE: ScheduleInfo = {
  ...FIXTURE_SCHEDULE_HOURLY,
  bot_id: "helper",
  id: "helper-scan",
  name: "Helper scan",
  last_run: null,
  session_id: null,
};

const SCHEDULES = [FIXTURE_SCHEDULE_MORNING, FIXTURE_SCHEDULE_HOURLY, HELPER_SCHEDULE];

interface FakeOptions {
  run?: (argv: string[], stdin?: string) => Envelope | Promise<Envelope>;
  scheduler?: SchedulerBrief;
  status?: typeof FIXTURE_SCHEDULER_STATUS;
  items?: ScheduleInfo[];
}

const seen: { argv: string[]; stdin?: string }[] = [];

function pageRun(argv: string[], options: FakeOptions = {}): Envelope {
  if (starts(argv, "bots", "schedules", "list")) {
    return ok({
      items: options.items ?? SCHEDULES,
      total: (options.items ?? SCHEDULES).length,
      scheduler: options.scheduler ?? { enabled: true, running: true },
    });
  }
  if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
  if (starts(argv, "departments", "list")) return ok(FIXTURE_DEPARTMENTS_LIST);
  if (starts(argv, "bots", "schedules", "show")) return ok(FIXTURE_SCHEDULE_DETAIL);
  if (starts(argv, "bots", "schedules", "runs")) return ok(FIXTURE_SCHEDULES_RUNS);
  if (starts(argv, "bots", "schedules", "preview")) {
    return ok(FIXTURE_SCHEDULE_PREVIEW);
  }
  if (starts(argv, "bots", "schedules", "status")) {
    return ok(options.status ?? FIXTURE_SCHEDULER_STATUS);
  }
  if (starts(argv, "bots", "schedules", "config")) return ok(FIXTURE_SCHEDULER_CONFIG);
  if (starts(argv, "bots", "schedules", "pause")) return ok(FIXTURE_SCHEDULE_STATE_ALL);
  if (starts(argv, "bots", "schedules", "resume")) return ok(FIXTURE_SCHEDULE_STATE_ALL);
  if (starts(argv, "bots", "schedules", "delete")) return ok(FIXTURE_SCHEDULE_DELETE);
  return ok({});
}

function makeTransport(options: FakeOptions = {}): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      if (options.run) return options.run(argv, stdin);
      return pageRun(argv, options);
    },
    stream(_argv: string[], _onEvent: (e: CliEvent) => void) {
      return { cancel() {}, done: Promise.resolve(ok({})) };
    },
  };
}

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 0, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

const listCalls = () =>
  seen.filter((call) => starts(call.argv, "bots", "schedules", "list")).map((call) => call.argv);

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="location">{location.search}</span>;
}

function renderPage(initial = "/bots/schedules", options: FakeOptions = {}) {
  setTransport(makeTransport(options));
  return render(
    <QueryClientProvider client={createTestQueryClient()}>
      <MemoryRouter initialEntries={[initial]}>
        <Schedules />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  seen.length = 0;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("Schedules page (ORG-13)", () => {
  it("maps the department, bot and status filters to list argv and the query string", async () => {
    renderPage();
    await screen.findByTestId("schedule-row-analyst-morning-report");

    expect(listCalls()).toEqual([["bots", "schedules", "list"]]);

    const department = screen.getByLabelText("Department");
    expect(department).toHaveValue("");
    expect(within(department).getByRole("option", { name: "Research" })).toBeInTheDocument();
    expect(within(department).getByRole("option", { name: "No department" })).toBeInTheDocument();

    fireEvent.change(department, { target: { value: "research" } });

    await waitFor(() => {
      expect(listCalls().at(-1)).toEqual([
        "bots",
        "schedules",
        "list",
        "--department",
        "research",
      ]);
    });

    const botSelect = screen.getByLabelText("Bot");
    expect(
      within(botSelect)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["All bots", "Analyst", "Scout"]);

    fireEvent.change(botSelect, { target: { value: "scout" } });

    await waitFor(() => {
      expect(listCalls().at(-1)).toEqual(["bots", "schedules", "list", "--", "scout"]);
    });

    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "paused" } });

    await waitFor(() => {
      expect(listCalls().at(-1)).toEqual([
        "bots",
        "schedules",
        "list",
        "--status",
        "paused",
        "--",
        "scout",
      ]);
    });

    expect(screen.getByTestId("location")).toHaveTextContent(
      "?department=research&bot=scout&status=paused",
    );
  });

  it("filters No department on the client without sending --department", async () => {
    renderPage("/bots/schedules?department=unassigned");
    await screen.findByTestId("schedule-row-helper-helper-scan");

    expect(screen.queryByTestId("schedule-row-analyst-morning-report")).not.toBeInTheDocument();
    expect(screen.queryByTestId("schedule-row-scout-hourly-scan")).not.toBeInTheDocument();
    expect(listCalls().at(-1)).toEqual(["bots", "schedules", "list"]);

    const botSelect = screen.getByLabelText("Bot");
    expect(
      within(botSelect)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["All bots", "Helper"]);
  });

  it("confirms before pausing every schedule and confirms before resuming", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderPage();
    await screen.findByTestId("schedule-row-analyst-morning-report");

    fireEvent.click(screen.getByTestId("pause-all"));
    expect(confirm).toHaveBeenCalledWith(
      "Pause every schedule? Nothing fires until you resume.",
    );
    expect(seen.some((call) => starts(call.argv, "bots", "schedules", "pause", "--all"))).toBe(
      false,
    );

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByTestId("pause-all"));
    await waitFor(() => {
      expect(seen.map((call) => call.argv)).toContainEqual([
        "bots",
        "schedules",
        "pause",
        "--all",
      ]);
    });
  });

  it("shows Resume all when paused and confirms the missed-run rule", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    renderPage("/bots/schedules", { scheduler: { enabled: false, running: true } });

    fireEvent.click(await screen.findByTestId("resume-all"));
    expect(confirm).toHaveBeenCalledWith(
      "Resume all schedules? Fire times missed while paused follow each schedule's missed-run rule.",
    );
    await waitFor(() => {
      expect(seen.map((call) => call.argv)).toContainEqual([
        "bots",
        "schedules",
        "resume",
        "--all",
      ]);
    });
  });

  it("shows the scheduler status and saves the settings", async () => {
    renderPage();
    await screen.findByTestId("schedule-row-analyst-morning-report");

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));

    const status = await screen.findByTestId("scheduler-status");
    const tick = formatLocalTime("2026-11-22T05:10:30Z", true).slice(11);
    expect(status).toHaveTextContent(
      `Scheduler: running in pbt serve (pid 12345), last tick ${tick}`,
    );
    expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "config"]);
    expect(seen.map((call) => call.argv)).toContainEqual(["bots", "schedules", "status"]);

    const max = screen.getByLabelText("Max concurrent runs");
    const zones = screen.getByLabelText("Default time zone");
    expect(max).toHaveValue(2);
    expect(zones).toHaveValue("UTC");

    fireEvent.change(max, { target: { value: "5" } });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    fireEvent.change(max, { target: { value: "4" } });
    fireEvent.change(zones, { target: { value: "Asia/Ho_Chi_Minh" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(seen.map((call) => call.argv)).toContainEqual([
        "bots",
        "schedules",
        "config",
        "--max-concurrent",
        "4",
        "--timezone",
        "Asia/Ho_Chi_Minh",
      ]);
    });
    await waitFor(() => {
      expect(screen.queryByTestId("scheduler-status")).not.toBeInTheDocument();
    });
  });

  it("shows Scheduler: not running when no scheduler holds the lock", async () => {
    renderPage("/bots/schedules", {
      status: { ...FIXTURE_SCHEDULER_STATUS, running: false, holder: null },
    });
    await screen.findByTestId("schedule-row-analyst-morning-report");

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect(await screen.findByTestId("scheduler-status")).toHaveTextContent(
      "Scheduler: not running",
    );
  });

  it("shows the page empty text", async () => {
    renderPage("/bots/schedules", { items: [] });
    expect(
      await screen.findByText(
        "No schedules yet. Open a bot and use New schedule, or ask the chief of staff in chat.",
      ),
    ).toBeInTheDocument();
  });

  it("shows a list error and reloads on Retry", async () => {
    let failList = true;
    renderPage("/bots/schedules", {
      run: (argv) => {
        if (starts(argv, "bots", "schedules", "list") && failList) {
          failList = false;
          return fail("SCHEDULE_INVALID", "the schedules cannot be read");
        }
        return pageRun(argv);
      },
    });

    expect(await screen.findByText("the schedules cannot be read")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("schedule-row-analyst-morning-report")).toBeInTheDocument();
  });

  it("links the Bots page header to the schedules page", async () => {
    setTransport(makeTransport());
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <MemoryRouter initialEntries={["/bots"]}>
          <Bots />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const link = await screen.findByRole("link", { name: "Schedules" });
    expect(link).toHaveAttribute("href", "/bots/schedules");
  });
});
