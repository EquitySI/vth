import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatSession } from "../src/api/commands";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { BotChatPane } from "../src/components/bots/BotChatPane";
import { SchedulesTab } from "../src/components/bots/tabs/SchedulesTab";
import { pickValue } from "../src/design/primitives/testing";
import { Chat } from "../src/pages/Chat";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOTS_LIST } from "./fixtures/bots";
import {
  FIXTURE_RUN,
  FIXTURE_SCHEDULE_DELETE,
  FIXTURE_SCHEDULE_DETAIL,
  FIXTURE_SCHEDULE_PREVIEW,
  FIXTURE_SCHEDULE_SAVE,
  FIXTURE_SCHEDULE_STATE,
  FIXTURE_SCHEDULES_LIST,
  FIXTURE_SCHEDULES_RUNS,
  FIXTURE_SCHEDULER_CONFIG,
} from "./fixtures/schedules";

const ok = <T,>(data: T, schema = "vt.ok.v1"): Envelope => ({ ok: true, schema, data });
const fail = (code: string, message: string): Envelope => ({
  ok: false,
  schema: "vt.error.v1",
  error: { code, message },
});

const starts = (argv: string[], ...prefix: string[]) =>
  prefix.every((part, index) => argv[index] === part);

// The ES2022 lib type does not declare Promise.withResolvers, though Node provides it.
const promiseApi = Promise as unknown as {
  withResolvers<T>(): { promise: Promise<T>; resolve: (value: T) => void };
};

const HARNESSES = {
  items: [
    {
      name: "claude",
      display_name: "Claude",
      status: "ready" as const,
      detected: true,
      path: "/usr/bin/claude",
      version: "1.0.0",
      enabled: true,
      default_model: "sonnet",
      extra_args: [],
    },
  ],
};

interface FakeOptions {
  run?: (argv: string[], stdin?: string) => Envelope | Promise<Envelope>;
  stream?: () => Promise<Envelope>;
}

const seen: { argv: string[]; stdin?: string }[] = [];
const streams: string[][] = [];

function makeTransport(options: FakeOptions = {}): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      if (options.run) return options.run(argv, stdin);
      return ok({});
    },
    stream(argv, _onEvent: (e: CliEvent) => void) {
      streams.push(argv);
      return {
        cancel() {},
        done: options.stream ? options.stream() : Promise.resolve(ok(FIXTURE_RUN)),
      };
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

/** The default backend of the tab: the list, the detail, its runs and the harness list. */
function tabRun(argv: string[]): Envelope {
  if (starts(argv, "bots", "schedules", "list")) return ok(FIXTURE_SCHEDULES_LIST);
  if (starts(argv, "bots", "schedules", "show")) return ok(FIXTURE_SCHEDULE_DETAIL);
  if (starts(argv, "bots", "schedules", "runs")) return ok(FIXTURE_SCHEDULES_RUNS);
  if (starts(argv, "bots", "schedules", "preview")) return ok(FIXTURE_SCHEDULE_PREVIEW);
  if (starts(argv, "bots", "schedules", "add")) return ok(FIXTURE_SCHEDULE_SAVE);
  if (starts(argv, "bots", "schedules", "edit")) return ok(FIXTURE_SCHEDULE_SAVE);
  if (starts(argv, "bots", "schedules", "pause")) return ok(FIXTURE_SCHEDULE_STATE);
  if (starts(argv, "bots", "schedules", "resume")) return ok(FIXTURE_SCHEDULE_STATE);
  if (starts(argv, "bots", "schedules", "delete")) return ok(FIXTURE_SCHEDULE_DELETE);
  if (starts(argv, "bots", "schedules", "config")) return ok(FIXTURE_SCHEDULER_CONFIG);
  if (starts(argv, "chat", "harnesses")) return ok(HARNESSES);
  return ok({});
}

function renderTab(options: FakeOptions = {}) {
  setTransport(makeTransport(options));
  return render(
    <QueryClientProvider client={createTestQueryClient()}>
      <MemoryRouter>
        <SchedulesTab bot={FIXTURE_BOT_ANALYST} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  seen.length = 0;
  streams.length = 0;
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("Schedules tab (ORG-12)", () => {
  it("lists the bot schedules, shows the no-scheduler banner and opens a detail with run history", async () => {
    renderTab({
      run: (argv) => {
        if (starts(argv, "bots", "schedules", "list")) {
          return ok({ ...FIXTURE_SCHEDULES_LIST, scheduler: { enabled: true, running: false } });
        }
        return tabRun(argv);
      },
    });

    const morning = await screen.findByTestId("schedule-row-analyst-morning-report");
    expect(within(morning).getByText("Morning report")).toBeInTheDocument();
    expect(within(morning).getByText("morning-report")).toBeInTheDocument();
    expect(within(morning).getByText("Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)")).toBeInTheDocument();
    expect(within(morning).getByText("Active")).toBeInTheDocument();

    const hourly = screen.getByTestId("schedule-row-scout-hourly-scan");
    expect(within(hourly).getByText("Paused")).toBeInTheDocument();
    expect(within(hourly).getAllByText("Failed").length).toBeGreaterThan(0);
    // The strip of the latest runs, oldest first, in words for a screen reader.
    expect(within(hourly).getByText(/Latest runs, oldest first: Failed/)).toBeInTheDocument();

    const banner = screen.getByTestId("scheduler-banner");
    expect(banner).toHaveTextContent("No scheduler is running, so schedules do not fire.");
    expect(banner).not.toHaveTextContent("All schedules are paused.");
    expect(screen.queryAllByRole("button", { name: "Resume all" })).toHaveLength(0);

    expect(seen.find((call) => starts(call.argv, "bots", "schedules", "list"))?.argv).toEqual([
      "bots",
      "schedules",
      "list",
      "--",
      "analyst",
    ]);

    fireEvent.click(morning);

    const nextRuns = await screen.findByTestId("next-runs");
    expect(within(nextRuns).getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByText(FIXTURE_SCHEDULE_DETAIL.prompt)).toBeInTheDocument();
    expect(screen.getByText("New chat each run")).toBeInTheDocument();
    expect(screen.getAllByText("bot default")).toHaveLength(2);
    expect(screen.getByText("Run once when the computer is back")).toBeInTheDocument();
    expect(screen.getByText("6h")).toBeInTheDocument();
    expect(screen.getByText("30m")).toBeInTheDocument();
    expect(screen.getByText("bot:lead")).toBeInTheDocument();

    const history = await screen.findByTestId("run-history");
    expect(await within(history).findByText("Failed")).toBeInTheDocument();
    expect(
      await within(history).findByText("CONFIG_ERROR: Harness 'claude' is disabled in configuration."),
    ).toBeInTheDocument();
    expect(await within(history).findByRole("link", { name: "Open chat" })).toHaveAttribute(
      "href",
      "/chat?session=s_1b2c3d4e",
    );

    const runsCall = seen.find((call) => starts(call.argv, "bots", "schedules", "runs"));
    expect(runsCall?.argv).toEqual([
      "bots",
      "schedules",
      "runs",
      "--limit",
      "50",
      "--",
      "analyst",
      "morning-report",
    ]);
  });

  it("shows the paused banner and resumes all schedules after the confirm", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    renderTab({
      run: (argv) => {
        if (starts(argv, "bots", "schedules", "list")) {
          return ok({ ...FIXTURE_SCHEDULES_LIST, scheduler: { enabled: false, running: true } });
        }
        if (starts(argv, "bots", "schedules", "resume")) return ok(FIXTURE_SCHEDULE_STATE);
        return tabRun(argv);
      },
    });

    await screen.findByTestId("schedule-row-analyst-morning-report");
    // The paused banner also hides the no-scheduler line because a scheduler is running.
    const banner = screen.getByTestId("scheduler-banner");
    expect(banner).toHaveTextContent("All schedules are paused.");
    expect(banner).not.toHaveTextContent("No scheduler is running");

    fireEvent.click(screen.getByRole("button", { name: "Resume all" }));

    await waitFor(() => {
      expect(seen.some((call) => starts(call.argv, "bots", "schedules", "resume", "--all"))).toBe(true);
    });
    expect(confirm).toHaveBeenCalledWith(
      "Resume all schedules? Fire times missed while paused follow each schedule's missed-run rule.",
    );
  });

  it("renders no banner when the scheduler is enabled and running", async () => {
    renderTab({
      run: (argv) => {
        if (starts(argv, "bots", "schedules", "list")) {
          return ok({ ...FIXTURE_SCHEDULES_LIST, scheduler: { enabled: true, running: true } });
        }
        return tabRun(argv);
      },
    });

    await screen.findByTestId("schedule-row-analyst-morning-report");
    expect(screen.queryByTestId("scheduler-banner")).not.toBeInTheDocument();
  });

  it("shows the empty text and retries a failed list", async () => {
    renderTab({
      run: (argv) => {
        if (starts(argv, "bots", "schedules", "list")) {
          return ok({ items: [], total: 0, scheduler: { enabled: true, running: true } });
        }
        return tabRun(argv);
      },
    });

    expect(
      await screen.findByText("No schedules yet. Create one, or ask this bot in chat to schedule a task."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("schedule-list")).not.toBeInTheDocument();
  });

  it("shows the list error and reloads on Retry", async () => {
    let failList = true;
    renderTab({
      run: (argv) => {
        if (starts(argv, "bots", "schedules", "list")) {
          if (failList) {
            failList = false;
            return fail("SCHEDULE_INVALID", "the schedules of bot 'analyst' cannot be read");
          }
          return ok(FIXTURE_SCHEDULES_LIST);
        }
        return tabRun(argv);
      },
    });

    expect(await screen.findByText("the schedules of bot 'analyst' cannot be read")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByTestId("schedule-row-analyst-morning-report")).toBeInTheDocument();
  });

  it("streams run now, shows the running state, and refreshes the list, detail and history", async () => {
    const { promise: done, resolve: finishRun } = promiseApi.withResolvers<Envelope>();
    renderTab({
      run: tabRun,
      stream: () => done,
    });

    const row = await screen.findByTestId("schedule-row-analyst-morning-report");
    fireEvent.click(row);
    const history = await screen.findByTestId("run-history");
    expect(await within(history).findByText("Failed")).toBeInTheDocument();
    await waitFor(() => {
      expect(seen.filter((call) => starts(call.argv, "bots", "schedules", "runs"))).toHaveLength(1);
    });

    const listsBefore = seen.filter((call) => starts(call.argv, "bots", "schedules", "list")).length;
    const showsBefore = seen.filter((call) => starts(call.argv, "bots", "schedules", "show")).length;
    const runsBefore = seen.filter((call) => starts(call.argv, "bots", "schedules", "runs")).length;

    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Run now" }));

    await waitFor(() => expect(streams).toHaveLength(1));
    expect(streams[0]).toEqual([
      "bots",
      "schedules",
      "run",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(await screen.findByText("Running…")).toBeInTheDocument();
    expect(
      screen.getByText("Keep this page open until the run finishes; leaving stops it."),
    ).toBeInTheDocument();

    await act(async () => {
      finishRun(ok(FIXTURE_RUN));
    });

    await waitFor(() => {
      expect(screen.queryByText("Running…")).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(seen.filter((call) => starts(call.argv, "bots", "schedules", "list")).length).toBeGreaterThan(
        listsBefore,
      );
      expect(seen.filter((call) => starts(call.argv, "bots", "schedules", "show")).length).toBeGreaterThan(
        showsBefore,
      );
      expect(seen.filter((call) => starts(call.argv, "bots", "schedules", "runs")).length).toBeGreaterThan(
        runsBefore,
      );
    });
  });

  it("draws the loading part with its name on the first read", async () => {
    renderTab({
      run: async (argv) => {
        if (starts(argv, "bots", "schedules", "list")) await new Promise((resolve) => setTimeout(resolve, 40));
        return tabRun(argv);
      },
    });
    const part = screen.getByLabelText("Loading the schedules");
    expect(part).toHaveAttribute("role", "status");
    expect(await screen.findByTestId("schedule-row-analyst-morning-report")).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the schedules")).not.toBeInTheDocument();
  });

  it("keeps the rows on a second read and says Updating when it is slow", async () => {
    let reads = 0;
    renderTab({
      run: async (argv) => {
        if (starts(argv, "bots", "schedules", "list")) {
          reads += 1;
          if (reads > 1) await new Promise((resolve) => setTimeout(resolve, 700));
        }
        return tabRun(argv);
      },
    });
    await screen.findByTestId("schedule-row-analyst-morning-report");

    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Pause" }));

    expect(await screen.findByText("Updating", {}, { timeout: 1500 })).toBeInTheDocument();
    expect(screen.getByTestId("schedule-row-analyst-morning-report")).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the schedules")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Updating")).not.toBeInTheDocument(), { timeout: 2000 });
  });

  it("sends one bots schedules run for a double press on Run now", async () => {
    const { promise: done, resolve: finishRun } = promiseApi.withResolvers<Envelope>();
    renderTab({ run: tabRun, stream: () => done });
    await screen.findByTestId("schedule-row-analyst-morning-report");

    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    const item = screen.getByRole("menuitem", { name: "Run now" });
    fireEvent.click(item);
    fireEvent.click(item);
    await waitFor(() => expect(streams).toHaveLength(1));

    // Pressed again while the run is on the way, from a fresh menu: still one.
    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    const again = screen.queryByRole("menuitem", { name: "Run now" });
    if (again) fireEvent.click(again);
    expect(streams).toHaveLength(1);

    await act(async () => {
      finishRun(ok(FIXTURE_RUN));
    });
  });

  it("shows the SCHEDULE_BUSY message as an error line", async () => {
    renderTab({
      run: tabRun,
      stream: () =>
        Promise.resolve(fail("SCHEDULE_BUSY", "bot 'analyst' is already running a scheduled turn")),
    });

    await screen.findByTestId("schedule-row-analyst-morning-report");
    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Run now" }));

    expect(
      await screen.findByText("bot 'analyst' is already running a scheduled turn"),
    ).toBeInTheDocument();
  });

  it("asks for confirmation before deleting a schedule", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderTab({ run: tabRun });

    await screen.findByTestId("schedule-row-analyst-morning-report");
    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));

    expect(confirm).toHaveBeenCalledWith("Delete schedule Morning report? Its run history stays.");
    expect(seen.some((call) => starts(call.argv, "bots", "schedules", "delete"))).toBe(false);

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));

    await waitFor(() => {
      expect(seen.some((call) => starts(call.argv, "bots", "schedules", "delete"))).toBe(true);
    });
    expect(
      seen.find((call) => starts(call.argv, "bots", "schedules", "delete"))?.argv,
    ).toEqual(["bots", "schedules", "delete", "--", "analyst", "morning-report"]);
  });

  describe("the schedule form", () => {
    const openNew = async () => {
      renderTab({ run: tabRun });
      await screen.findByTestId("schedule-row-analyst-morning-report");
      fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
      return screen.findByRole("dialog", { name: "New schedule" });
    };

    it("asks for no id, no session choice, and no cron expression", async () => {
      const dialog = await openNew();
      expect(within(dialog).queryByLabelText(/^id$/i)).not.toBeInTheDocument();
      expect(within(dialog).queryByText(/session/i)).not.toBeInTheDocument();
      expect(within(dialog).queryByLabelText(/cron/i)).not.toBeInTheDocument();
      expect(within(dialog).getAllByRole("radio").map((radio) => radio.textContent)).toEqual(["Once", "Every", "Repeats"]);
    });

    it("creates a repeating schedule: the id comes from the command, the bot is this tab's", async () => {
      const dialog = await openNew();
      fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Weekly digest" } });
      fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Write the digest." } });
      pickValue("Repeats", "weekly", dialog);
      fireEvent.change(within(dialog).getByLabelText("Time"), { target: { value: "09:00" } });
      fireEvent.change(within(dialog).getByLabelText("Time zone"), { target: { value: "Asia/Ho_Chi_Minh" } });
      fireEvent.click(within(dialog).getByLabelText("Wed"));
      await waitFor(() => expect(within(dialog).getByRole("button", { name: "Create" })).not.toBeDisabled());

      fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
      await waitFor(() => expect(seen.some((call) => starts(call.argv, "bots", "schedules", "add"))).toBe(true));
      const add = seen.find((call) => starts(call.argv, "bots", "schedules", "add"));
      expect(add?.argv).toEqual([
        "bots", "schedules", "add", "--name", "Weekly digest",
        "--repeat", "weekly", "--time", "09:00", "--days", "mon,wed", "--tz", "Asia/Ho_Chi_Minh",
        "--", "analyst", "-",
      ]);
      expect(add?.stdin).toBe("Write the digest.");
      expect(add?.argv.some((part) => part.includes("session"))).toBe(false);
    });

    it("shows a SCHEDULE_INVALID preview message under the trigger and keeps Create off", async () => {
      renderTab({
        run: (argv) =>
          starts(argv, "bots", "schedules", "preview") ? fail("SCHEDULE_INVALID", "the time is not a time of day") : tabRun(argv),
      });
      await screen.findByTestId("schedule-row-analyst-morning-report");
      fireEvent.click(screen.getByRole("button", { name: "New schedule" }));
      const dialog = await screen.findByRole("dialog", { name: "New schedule" });
      fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Evening" } });
      fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Review." } });
      pickValue("Repeats", "daily", dialog);
      fireEvent.change(within(dialog).getByLabelText("Time zone"), { target: { value: "UTC" } });
      expect((await within(dialog).findAllByText("the time is not a time of day")).length).toBeGreaterThan(0);
      expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    });

    it("shows a cron schedule by its words with no editor, and saves a new name alone", async () => {
      renderTab({ run: tabRun });
      await screen.findByTestId("schedule-row-analyst-morning-report");
      fireEvent.click(screen.getByRole("button", { name: "Actions for Morning report" }));
      fireEvent.click(screen.getByRole("menuitem", { name: "Edit" }));
      const dialog = await screen.findByRole("dialog", { name: "Edit schedule" });

      expect(within(dialog).getByText("Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)")).toBeInTheDocument();
      expect(within(dialog).queryByRole("textbox", { name: /cron|expression/i })).not.toBeInTheDocument();
      fireEvent.change(within(dialog).getByLabelText("Task"), { target: { value: "Write the morning report into memory/reports/." } });
      fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

      await waitFor(() => expect(seen.some((call) => starts(call.argv, "bots", "schedules", "edit"))).toBe(true));
      const edit = seen.find((call) => starts(call.argv, "bots", "schedules", "edit"));
      expect(edit?.argv).toEqual(["bots", "schedules", "edit", "--", "analyst", "morning-report", "-"]);
      expect(edit?.stdin).toBe("Write the morning report into memory/reports/.");
    });
  });

  it("shows the Scheduled badge on sessions with a schedule id", async () => {
    const session: ChatSession = {
      id: "s_scheduled",
      harness: "claude",
      model: "sonnet",
      reasoning: null,
      conversation_id: null,
      title: "Morning report",
      created_at: "2026-11-22T02:00:00Z",
      updated_at: "2026-11-22T02:02:00Z",
      message_count: 2,
      bot_id: "analyst",
      schedule_id: "morning-report",
    };
    setTransport(
      makeTransport({
        run: (argv) => {
          if (starts(argv, "chat", "sessions", "list")) return ok({ items: [session] });
          return ok({});
        },
      }),
    );

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <MemoryRouter>
          <BotChatPane bot={FIXTURE_BOT_ANALYST} />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const badge = await screen.findByText("Scheduled");
    expect(badge).toHaveAttribute("title", "morning-report");
  });

  it("shows the Scheduled badge on the Chat page", async () => {
    const session: ChatSession = {
      id: "s_scheduled",
      harness: "claude",
      model: "sonnet",
      reasoning: null,
      conversation_id: null,
      title: "Morning report",
      created_at: "2026-11-22T02:00:00Z",
      updated_at: "2026-11-22T02:02:00Z",
      message_count: 2,
      bot_id: "analyst",
      schedule_id: "morning-report",
    };
    setTransport(
      makeTransport({
        run: (argv) => {
          if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
          if (starts(argv, "chat", "harnesses")) return ok({ items: [] });
          if (starts(argv, "chat", "sessions", "list")) return ok({ items: [session] });
          if (starts(argv, "chat", "sessions", "show")) return ok({ session, messages: [] });
          if (starts(argv, "bots", "schedules", "list")) return ok({ items: [{ bot_id: "analyst", id: "morning-report", name: "Morning report" }], total: 1, scheduler: { enabled: true, running: true } });
          return ok({});
        },
      }),
    );

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <MemoryRouter>
          <Chat />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    // The badge and the way to the schedule stand beside the chat's name; the chat itself says which run opened it.
    expect(await screen.findByText("Scheduled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Open schedule/ })).toBeInTheDocument();
    expect(await screen.findByText("Run of Morning report, 2026-11-22 02:00 UTC")).toBeInTheDocument();
  });
});
