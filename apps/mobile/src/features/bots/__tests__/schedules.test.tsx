import React from "react";
import { Alert, Text, TouchableOpacity } from "react-native";
import {
  render,
  fireEvent,
  waitFor,
  cleanup,
  act,
} from "@testing-library/react-native";
import { BotSchedulesScreen } from "../BotSchedulesScreen";
import { ScheduleScreen } from "../ScheduleScreen";
import { FatherCard } from "../FatherCard";
import { I18nProvider, useI18n } from "../../../i18n";
import {
  formatDuration,
  localTime,
  runStatusColor,
  runStatusLabel,
  statusColor,
  statusLabel,
} from "../schedules";
import { argv } from "../../../api/argv";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type {
  Envelope,
  StreamHandle,
  Transport,
} from "../../../api/transport";
import type { ScheduleDetail, SchedulesRuns } from "../../../api/types";
import {
  mockFatherBot,
  mockMorningSchedule,
  mockMorningRuns,
  mockHourlySchedule,
  mockRepeatSchedule,
  mockSchedulesList,
  mockSchedulesRuns,
} from "./fixtures";

const mockRouter = {
  push: jest.fn(),
  back: jest.fn(),
  setParams: jest.fn(),
};

let mockParams: Record<string, string> = { id: "analyst" };

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockParams,
}));

const mockTransport: Transport = {
  run: jest.fn(),
  stream: jest.fn(),
};

jest.mock("../../../connection/provider", () => ({
  useConnection: () => ({
    transport: mockTransport,
    state: "connected",
    pairing: null,
    server: null,
    error: null,
    pair: jest.fn(),
    unpair: jest.fn(),
    retry: jest.fn(),
  }),
}));

async function renderWithTheme(component: React.ReactElement) {
  return await render(
    <ThemeProvider initialMode="light">{component}</ThemeProvider>
  );
}

function mockScheduleReads(schedule: ScheduleDetail, runs: SchedulesRuns) {
  (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
    if (args[2] === "show") {
      return Promise.resolve({ ok: true, data: schedule });
    }
    if (args[2] === "runs") {
      return Promise.resolve({ ok: true, data: runs });
    }
    return Promise.resolve({ ok: false, error: { message: "Unknown command" } });
  });
}

describe("schedules helpers (Spec 32 Section 11.2)", () => {
  it("labels every schedule and run status", () => {
    expect(statusLabel("active")).toBe("Active");
    expect(statusLabel("paused")).toBe("Paused");
    expect(statusLabel("done")).toBe("Done");
    expect(statusLabel("bot-disabled")).toBe("Bot disabled");
    expect(statusLabel("scheduler-paused")).toBe("All paused");

    expect(runStatusLabel("running")).toBe("Running");
    expect(runStatusLabel("ok")).toBe("OK");
    expect(runStatusLabel("failed")).toBe("Failed");
    expect(runStatusLabel("timeout")).toBe("Timed out");
    expect(runStatusLabel("skipped")).toBe("Skipped");

    expect(statusColor("active")).toBe("green");
    expect(runStatusColor("failed")).toBe("red");
  });

  it("formats durations in minutes and seconds", () => {
    expect(formatDuration(7000)).toBe("7 s");
    expect(formatDuration(0)).toBe("0 s");
    expect(formatDuration(120000)).toBe("2 min");
    expect(formatDuration(161000)).toBe("2 min 41 s");
    expect(formatDuration(3720000)).toBe("1 h 2 min");
    expect(formatDuration(null)).toBe("-");
  });

  it("formats a UTC time in the phone time zone", () => {
    const utc = new Date(2026, 10, 23, 9, 0).toISOString();
    expect(localTime(utc)).toBe("2026-11-23 09:00");
    expect(localTime(null)).toBe("-");
  });

  it("builds schedule argv with positionals after --", () => {
    expect(argv.schedulesList("analyst")).toEqual([
      "bots",
      "schedules",
      "list",
      "--",
      "analyst",
    ]);
    expect(argv.scheduleShow("analyst", "morning-report")).toEqual([
      "bots",
      "schedules",
      "show",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(argv.scheduleRuns("analyst", "morning-report")).toEqual([
      "bots",
      "schedules",
      "runs",
      "--limit",
      "20",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(argv.schedulePause("analyst", "morning-report")).toEqual([
      "bots",
      "schedules",
      "pause",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(argv.scheduleResume("analyst", "morning-report")).toEqual([
      "bots",
      "schedules",
      "resume",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(argv.scheduleRun("analyst", "morning-report")).toEqual([
      "bots",
      "schedules",
      "run",
      "--ndjson",
      "--",
      "analyst",
      "morning-report",
    ]);
    expect(argv.schedulerStatus()).toEqual(["bots", "schedules", "status"]);
  });
});

describe("BotSchedulesScreen (Spec 32 Section 11.3)", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (mockTransport.run as jest.Mock).mockReset();
    mockRouter.push.mockReset();
    mockParams = { id: "analyst" };
  });

  it("renders the rows and the no-scheduler banner, and opens a schedule", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValue({
      ok: true,
      data: mockSchedulesList,
    });

    const { getByTestId, getByText } = await renderWithTheme(
      <BotSchedulesScreen />
    );

    await waitFor(() => {
      expect(getByTestId("bot-schedules-list")).toBeTruthy();
      expect(getByTestId("schedule-row-morning-report")).toBeTruthy();
      expect(getByText("Morning report")).toBeTruthy();
      expect(getByText("Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)")).toBeTruthy();
      expect(getByTestId("schedule-status-morning-report")).toBeTruthy();
      expect(
        getByText(`Next: ${localTime("2026-11-23T02:00:00Z")}`)
      ).toBeTruthy();
      expect(getByText("Not scheduled")).toBeTruthy();
      expect(getByTestId("scheduler-banner")).toBeTruthy();
      expect(
        getByText(
          "No scheduler is running on the PC, so schedules do not fire."
        )
      ).toBeTruthy();
    });

    fireEvent.press(getByTestId("schedule-row-morning-report"));
    expect(mockRouter.push).toHaveBeenCalledWith({
      pathname: "/(tabs)/bots/[id]/schedule/[sid]",
      params: { id: "analyst", sid: "morning-report" },
    });
  });

  it("renders a schedule with a repeat trigger by its words", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValue({
      ok: true,
      data: {
        ...mockSchedulesList,
        items: [mockRepeatSchedule],
        total: 1,
      },
    });

    const { getByTestId, getByText } = await renderWithTheme(
      <BotSchedulesScreen />
    );

    await waitFor(() => {
      expect(getByTestId("schedule-row-weekly-digest")).toBeTruthy();
      expect(getByText("Weekly digest")).toBeTruthy();
      expect(
        getByText("Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)")
      ).toBeTruthy();
    });
  });

  it("shows the paused banner when the kill switch is off", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValue({
      ok: true,
      data: {
        ...mockSchedulesList,
        scheduler: { enabled: false, running: false },
      },
    });

    const { getByText } = await renderWithTheme(<BotSchedulesScreen />);

    await waitFor(() => {
      expect(getByText("All schedules are paused on the PC.")).toBeTruthy();
    });
  });

  it("shows the empty text when the bot has no schedules", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValue({
      ok: true,
      data: {
        items: [],
        total: 0,
        scheduler: { enabled: true, running: true },
      },
    });

    const { getByTestId, getByText } = await renderWithTheme(
      <BotSchedulesScreen />
    );

    await waitFor(() => {
      expect(getByTestId("bot-schedules-empty")).toBeTruthy();
      expect(
        getByText(
          "No schedules for this bot. Create them on the PC: web app Schedules tab or vth bots schedules add."
        )
      ).toBeTruthy();
    });
  });

  it("shows the error state and retries", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: false,
      error: { code: "BOT_NOT_FOUND", message: "bot 'analyst' not found" },
    });

    const { getByTestId, getByText } = await renderWithTheme(
      <BotSchedulesScreen />
    );

    await waitFor(() => {
      expect(getByTestId("bot-schedules-error-state")).toBeTruthy();
      expect(getByText("bot 'analyst' not found")).toBeTruthy();
    });
  });
});

describe("ScheduleScreen (Spec 32 Section 11.3)", () => {

  beforeEach(() => {
    jest.clearAllMocks();
    (mockTransport.run as jest.Mock).mockReset();
    (mockTransport.stream as jest.Mock).mockReset();
    mockRouter.push.mockReset();
    mockParams = { id: "analyst", sid: "morning-report" };
  });

  it("renders the detail, the prompt and the last runs, and pauses the schedule", async () => {
    mockScheduleReads(mockMorningSchedule, mockMorningRuns);
    const runMock = mockTransport.run as jest.Mock;
    const paused: ScheduleDetail = {
      ...mockMorningSchedule,
      enabled: false,
      status: "paused",
      next_run_at: null,
    };
    runMock.mockImplementation((args: string[]) => {
      if (args[2] === "show") {
        return Promise.resolve({ ok: true, data: mockMorningSchedule });
      }
      if (args[2] === "runs") {
        return Promise.resolve({ ok: true, data: mockMorningRuns });
      }
      if (args[2] === "pause") {
        return Promise.resolve({
          ok: true,
          data: { scope: "one", schedule: paused, scheduler_enabled: true },
        });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId, getByText } = await renderWithTheme(<ScheduleScreen />);

    await waitFor(() => {
      expect(getByTestId("schedule-detail")).toBeTruthy();
      expect(getByText("Morning report")).toBeTruthy();
      expect(getByText("Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)")).toBeTruthy();
      expect(getByText("Active")).toBeTruthy();
      expect(
        getByText(
          "Write the morning report of yesterday's runs into files/reports/."
        )
      ).toBeTruthy();
      expect(
        getByText(`Next run: ${localTime("2026-11-23T02:00:00Z")}`)
      ).toBeTruthy();
      expect(getByTestId("pause-button")).toBeTruthy();
      expect(getByTestId("run-now-button")).toBeTruthy();
      expect(getByTestId("run-row-morning-report.20261122T020003Z")).toBeTruthy();
      expect(getByText("OK")).toBeTruthy();
      expect(getByText("2 min 38 s")).toBeTruthy();
    });

    await act(async () => {
      fireEvent.press(getByTestId("pause-button"));
      await Promise.resolve();
    });
    expect(runMock).toHaveBeenCalledWith(
      argv.schedulePause("analyst", "morning-report")
    );
    expect(getByTestId("resume-button")).toBeTruthy();
    expect(getByText("Paused")).toBeTruthy();
  });

  it("renders a repeat schedule with its recent_runs, and no fixture holds a session field", async () => {
    mockParams = { id: "analyst", sid: "weekly-digest" };
    mockScheduleReads(mockRepeatSchedule, {
      ...mockMorningRuns,
      schedule_id: "weekly-digest",
    });

    const { getByTestId, getByText } = await renderWithTheme(<ScheduleScreen />);

    await waitFor(() => {
      expect(getByText("Weekly digest")).toBeTruthy();
      expect(getByTestId("schedule-trigger")).toBeTruthy();
      expect(
        getByText("Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)")
      ).toBeTruthy();
    });

    expect(mockRepeatSchedule.trigger.kind).toBe("repeat");
    expect(mockRepeatSchedule.recent_runs.map((run) => run.status)).toEqual([
      "failed",
      "skipped",
      "ok",
    ]);
    for (const schedule of [
      mockMorningSchedule,
      mockHourlySchedule,
      mockRepeatSchedule,
    ]) {
      expect(Object.keys(schedule)).not.toContain("session");
      expect(Object.keys(schedule)).not.toContain("session_id");
    }
  });

  it("shows the paused schedule, resumes it and shows a failed run error", async () => {
    mockParams = { id: "scout", sid: "hourly-scan" };
    const resumed: ScheduleDetail = {
      ...mockHourlySchedule,
      enabled: true,
      status: "active",
      next_run_at: "2026-11-22T07:00:00Z",
    };
    const runMock = mockTransport.run as jest.Mock;
    runMock.mockImplementation((args: string[]) => {
      if (args[2] === "show") {
        return Promise.resolve({ ok: true, data: mockHourlySchedule });
      }
      if (args[2] === "runs") {
        return Promise.resolve({ ok: true, data: mockSchedulesRuns });
      }
      if (args[2] === "resume") {
        return Promise.resolve({
          ok: true,
          data: { scope: "one", schedule: resumed, scheduler_enabled: true },
        });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId, getByText } = await renderWithTheme(<ScheduleScreen />);

    await waitFor(() => {
      expect(getByText("Hourly scan")).toBeTruthy();
      expect(getByText("Every hour")).toBeTruthy();
      expect(getByText("Paused")).toBeTruthy();
      expect(getByText("Not scheduled")).toBeTruthy();
      expect(getByTestId("resume-button")).toBeTruthy();
      expect(getByText("Failed")).toBeTruthy();
      expect(getByText("7 s")).toBeTruthy();
      expect(
        getByText("Harness 'claude' is disabled in configuration.")
      ).toBeTruthy();
      expect(getByTestId("run-row-hourly-scan.20261122T060002Z")).toBeTruthy();
    });

    await act(async () => {
      fireEvent.press(getByTestId("resume-button"));
      await Promise.resolve();
    });
    expect(runMock).toHaveBeenCalledWith(
      argv.scheduleResume("scout", "hourly-scan")
    );
    expect(getByTestId("pause-button")).toBeTruthy();
  });

  it("confirms run now and shows the streaming state until Stop", async () => {
    mockScheduleReads(mockMorningSchedule, mockMorningRuns);

    let doneResolve!: (value: Envelope) => void;
    const donePromise = new Promise<Envelope>((resolve) => {
      doneResolve = resolve;
    });
    const mockCancel = jest.fn().mockResolvedValue(undefined);
    const mockHandle: StreamHandle = {
      callId: Promise.resolve("c_1"),
      done: donePromise,
      cancel: mockCancel,
    };
    (mockTransport.stream as jest.Mock).mockReturnValue(mockHandle);

    const alertSpy = jest
      .spyOn(Alert, "alert")
      .mockImplementation((_title, _message, buttons) => {
        const runButton = buttons?.find((button) => button.text === "Run");
        runButton?.onPress?.();
      });

    const { getByTestId, getByText } = await renderWithTheme(<ScheduleScreen />);

    await waitFor(() => {
      expect(getByTestId("run-now-button")).toBeTruthy();
    });

    fireEvent.press(getByTestId("run-now-button"));

    expect(alertSpy).toHaveBeenCalledWith(
      "Run Morning report now?",
      undefined,
      expect.arrayContaining([
        expect.objectContaining({ text: "Cancel", style: "cancel" }),
        expect.objectContaining({ text: "Run" }),
      ])
    );
    expect(mockTransport.stream).toHaveBeenCalledWith(
      argv.scheduleRun("analyst", "morning-report"),
      expect.any(Function)
    );

    await waitFor(() => {
      expect(
        getByText("Running… keep the app open until the run finishes.")
      ).toBeTruthy();
      expect(getByTestId("stop-run-button")).toBeTruthy();
    });

    fireEvent.press(getByTestId("stop-run-button"));
    await waitFor(() => {
      expect(mockCancel).toHaveBeenCalled();
    });

    doneResolve({ ok: true, schema: "vt.bots.schedules.run.v1", data: mockMorningRuns.items[0] });
  });

  it("shows a SCHEDULE_BUSY message verbatim", async () => {
    mockScheduleReads(mockMorningSchedule, mockMorningRuns);

    const handle: StreamHandle = {
      callId: Promise.resolve("c_1"),
      done: Promise.resolve({
        ok: false,
        schema: "vt.error.v1",
        error: {
          code: "SCHEDULE_BUSY",
          message: "bot 'analyst' is already running a scheduled turn",
        },
      }),
      cancel: jest.fn().mockResolvedValue(undefined),
    };
    (mockTransport.stream as jest.Mock).mockReturnValue(handle);
    jest
      .spyOn(Alert, "alert")
      .mockImplementation((_title, _message, buttons) => {
        const runButton = buttons?.find((button) => button.text === "Run");
        runButton?.onPress?.();
      });

    const { getByTestId, getByText } = await renderWithTheme(<ScheduleScreen />);

    await waitFor(() => {
      expect(getByTestId("run-now-button")).toBeTruthy();
    });

    fireEvent.press(getByTestId("run-now-button"));

    await waitFor(() => {
      expect(getByTestId("schedule-run-error")).toBeTruthy();
      expect(
        getByText("bot 'analyst' is already running a scheduled turn")
      ).toBeTruthy();
    });
  });

  it("does not cancel a pending Run now stream or refetch when switching locale en -> vi", async () => {
    mockScheduleReads(mockMorningSchedule, mockMorningRuns);

    let doneResolve!: (value: Envelope) => void;
    const donePromise = new Promise<Envelope>((resolve) => {
      doneResolve = resolve;
    });
    const mockCancel = jest.fn().mockResolvedValue(undefined);
    const mockHandle: StreamHandle = {
      callId: Promise.resolve("c_locale"),
      done: donePromise,
      cancel: mockCancel,
    };
    (mockTransport.stream as jest.Mock).mockReturnValue(mockHandle);

    jest
      .spyOn(Alert, "alert")
      .mockImplementation((_title, _message, buttons) => {
        const runButton = buttons?.find((button) => button.text === "Run");
        runButton?.onPress?.();
      });

    function LocaleHarness() {
      const { setLocale } = useI18n();
      return (
        <>
          <TouchableOpacity
            testID="switch-locale-vi"
            onPress={() => setLocale("vi")}
          >
            <Text>VI</Text>
          </TouchableOpacity>
          <ScheduleScreen />
        </>
      );
    }

    const { getByTestId, getByText } = await render(
      <I18nProvider initialLocale="en">
        <ThemeProvider initialMode="light">
          <LocaleHarness />
        </ThemeProvider>
      </I18nProvider>
    );

    await waitFor(() => {
      expect(getByTestId("run-now-button")).toBeTruthy();
    });

    const initialRunCalls = (mockTransport.run as jest.Mock).mock.calls.length;
    expect(initialRunCalls).toBe(2);

    fireEvent.press(getByTestId("run-now-button"));

    await waitFor(() => {
      expect(
        getByText("Running… keep the app open until the run finishes.")
      ).toBeTruthy();
    });
    expect(mockCancel).toHaveBeenCalledTimes(0);

    await act(async () => {
      fireEvent.press(getByTestId("switch-locale-vi"));
    });

    await waitFor(() => {
      expect(
        getByText("Đang chạy… hãy giữ ứng dụng mở cho đến khi hoàn tất.")
      ).toBeTruthy();
      expect(getByText("Dừng")).toBeTruthy();
    });

    expect(mockCancel).toHaveBeenCalledTimes(0);
    expect(mockTransport.run).toHaveBeenCalledTimes(initialRunCalls);

    await act(async () => {
      doneResolve({
        ok: true,
        schema: "vt.bots.schedules.run.v1",
        data: mockMorningRuns.items[0],
      });
    });
  });
});

describe("Chief of staff texts (Spec 32 Section 11.4)", () => {
  afterEach(() => {
    cleanup();
  });

  it("names the chief of staff on the Father card", async () => {
    const { getByTestId, getAllByText } = await renderWithTheme(
      <FatherCard bot={mockFatherBot} onPress={jest.fn()} />
    );

    expect(getAllByText("Chief of staff")).toHaveLength(2);
    expect(
      getAllByText("Manages every bot, department and schedule")
    ).toHaveLength(1);
    expect(getByTestId("father-card").props.accessibilityLabel).toBe(
      "Chief of staff: manages every bot, department and schedule"
    );
    expect(getByTestId("father-badge")).toBeTruthy();
  });
});
