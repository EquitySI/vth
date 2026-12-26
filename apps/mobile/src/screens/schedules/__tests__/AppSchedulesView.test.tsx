import { screen } from "@testing-library/react-native";
import type { ReactNode } from "react";
import type { RunInfo } from "../../../api/types";
import { ApiError, type ScreenState } from "../../../design/contract/common";
import { noop } from "../../../design/primitives/__tests__/harness";
import { BesideList, useBeside } from "../../shared/BesideList";
import { runInfo, schedule } from "../../shared/__tests__/botsPc";
import { Frame, NOW, NOW_ISO, PHONE, ago, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { AddScheduleSheet } from "../AddScheduleSheet";
import { AppSchedulesView, initialSchedulesUi, type AppSchedulesViewProps, type SchedulesUi } from "../AppSchedulesView";
import { ScheduleDetailView, initialScheduleUi, type ScheduleDetailUi } from "../ScheduleDetailView";
import { emptyForm, whenKey, whenOf, type ScheduleForm } from "../addSchedule";
import type { SchedulePage, ScheduleRow, SchedulesData } from "../client";

// One test for each state of Schedules in the design, on a phone and on a tablet on its side, in English and in Vietnamese.

const later = (minutes: number): string => new Date(NOW.getTime() + minutes * 60_000).toISOString();
const row = (agent: [string, string], id: string, name: string, over: Partial<ScheduleRow> = {}): ScheduleRow => ({
  ...schedule(id, { bot_id: agent[0], name, trigger_text: "Every weekday at 08:00 (UTC)", next_run_at: later(180), last_run: { run_id: `${id}.1`, status: "ok", started_at: ago(600), finished_at: ago(598) } }),
  bot_name: agent[1],
  ...over,
});
const CHIEF: [string, string] = ["father", "Chief of staff"];
const SCOUT: [string, string] = ["scout", "Scout"];

const BRIEF = row(CHIEF, "morning-brief", "Morning brief", { prompt: "Write the brief of the day." });
const LOGIN = row(CHIEF, "login", "Broker login", { kind: "command", command: "broker-login", prompt: null });
const WATCH = row(SCOUT, "watch", "Intraday check", { trigger_text: "Every 30 minutes", next_run_at: later(20) });
const DATA = row(SCOUT, "data", "Data check", { last_run: { run_id: "data.1", status: "failed", started_at: ago(60), finished_at: ago(59) } });
const REVIEW = row(SCOUT, "review", "Weekly review", { enabled: false, status: "paused", next_run_at: null });
const ONCE = row(SCOUT, "once", "Index change", { trigger_text: "Once on 2026-12-01 at 09:00 (UTC)", status: "done", next_run_at: null });

const listOf = (items: ScheduleRow[], scheduler = { enabled: true, running: true }): SchedulesData => ({ scheduler, items, agents: [{ id: "scout", name: "Scout" }] });
const READY = listOf([BRIEF, LOGIN, WATCH, DATA, REVIEW, ONCE]);
const full = <T,>(data: T): ScreenState<T> => fullState(data, NOW_ISO);
const failure = new ApiError({ code: "NETWORK", message: "The computer did not answer.", problems: [], retryable: true, command: null }).view;

const HINT = { icon: "calendar", title: "No schedule is open", text: "Tap one to see its runs and its task here." } as const;

type Draw = Partial<Omit<AppSchedulesViewProps, "ui">> & { ui?: Partial<SchedulesUi>; detail?: ReactNode; over?: ReactNode };
type Check = (way: Way & { t: (en: string, vi: string) => string }) => void | Promise<void>;

function ways({ ui, detail, over, ...props }: Draw, check: Check, data?: unknown) {
  const list = (
    <AppSchedulesView state={full(READY)} ui={{ ...initialSchedulesUi, ...ui }} flips={{}} change={null} onUi={noop} onRetry={noop} onOpen={noop} onToggle={noop} onAdd={noop} onResumeAll={noop} {...props} />
  );
  return inEveryWay(
    <Frame address="/agents/schedules">
      <BesideList list={list} detail={detail} hint={HINT} />
      {over}
    </Frame>,
    (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }),
    { data: [READY, props.state?.data, props.change, data] },
  );
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
const toggle = (name: string | RegExp) => screen.getByRole("switch", { name });
const noToggle = (name: string | RegExp) => screen.queryByRole("switch", { name });

/** A row of the list as a person reads it. */
const lineOf = (title: string): string => {
  const found = screen.getAllByRole("button").filter((element) => textOf(element).includes(title));
  return textOf(found[0]!);
};

const RUNS: RunInfo[] = [
  runInfo("r3", { schedule_id: "morning-brief", status: "ok", started_at: ago(600), session_id: "s_3", duration_ms: 42_000 }),
  runInfo("r2", { schedule_id: "morning-brief", status: "failed", started_at: ago(2_040), session_id: null, error: { code: "HARNESS", message: "The harness exited with code 1." } }),
  runInfo("r1", { schedule_id: "morning-brief", status: "skipped", reason: "missed", started_at: ago(3_480), session_id: null }),
];
const page = (item: ScheduleRow, runs: SchedulePage["runs"] = RUNS): SchedulePage => ({ detail: { ...item, next_runs: item.next_run_at ? [item.next_run_at, later(1_620)] : [] }, runs });

function Detail({ state, ui }: { state: ScreenState<SchedulePage>; ui?: Partial<ScheduleDetailUi> }) {
  const beside = useBeside();
  return <ScheduleDetailView state={state} ui={{ ...initialScheduleUi, ...ui }} onBack={beside ? undefined : noop} onRetry={noop} onUi={noop} onToggle={noop} onRun={noop} onStop={noop} onOpenChat={noop} />;
}
const opened = (item: ScheduleRow, check: Check, ui?: Partial<ScheduleDetailUi>, state = full(page(item))) =>
  ways({ current: `${item.bot_id}:${item.id}`, detail: <Detail state={state} {...(ui ? { ui } : {})} /> }, check, [state.data, ui]);

const adding = (over: Partial<ScheduleForm>, check: Check) => {
  const form = { ...emptyForm("", "UTC"), ...over };
  return ways({ over: <AddScheduleSheet form={form} agents={[{ id: "scout", name: "Scout" }]} onField={noop} onSave={noop} onClose={noop} /> }, check, [form, ["Asia/Ho_Chi_Minh"]]);
};
const known = (form: ScheduleForm, runs = 1): ScheduleForm => ({
  ...form,
  preview: { is: "known", of: whenKey(whenOf(form)), info: { trigger: BRIEF.trigger, trigger_text: "Every Monday at 09:00 (UTC)", fires_per_day: runs, next_runs: [1, 2, 3, 4, 5].map((week) => later(week * 10_080)) } },
});
const FILLED = known({ ...emptyForm("scout", "UTC"), name: "Weekly review", task: "Review the runs of this week.", repeat: "weekly", days: ["mon"], time: "09:00" });

describe("app-schedules", () => {
  it("app-schedules ready", async () => {
    await ways({}, ({ t, width }) => {
      expect(screen.getByText(t("6 schedules, 4 on", "6 lịch chạy, 4 đang bật"))).toBeTruthy();
      expect(lineOf("Morning brief")).toContain(t("Next in 3 h", "Lần tới sau 3 giờ"));
      expect(lineOf("Data check")).toContain(t("Last run failed", "Lần chạy gần nhất bị lỗi"));
      expect(lineOf("Broker login")).toContain(t("Command", "Câu lệnh"));
      expect(lineOf("Weekly review")).toContain(t("Off", "Tắt"));
      expect(lineOf("Index change")).toContain(t("Finished, it ran once", "Xong, chỉ chạy một lần"));
      expect(toggle(t("Morning brief is on", "Morning brief đang bật")).props.accessibilityState.checked).toBe(true);
      expect(toggle(t("Weekly review is on", "Weekly review đang bật")).props.accessibilityState.checked).toBe(false);
      // A command schedule is only read here, and one that ran once has nothing left to turn on.
      expect(noToggle(/^Broker login/)).toBeNull();
      expect(noToggle(/^Index change/)).toBeNull();
      expect(noButton(t("Pause all", "Tạm dừng hết"))).toBeNull();
      expect(screen.queryByText(t("No schedule is open", "Chưa mở lịch chạy nào")) !== null).toBe(width !== PHONE);
    });
  });

  it("app-schedules loading", async () => {
    await ways({ state: loadingState() }, ({ t }) => {
      expect(screen.getByLabelText(t("Loading the schedules", "Đang tải lịch chạy"))).toBeTruthy();
    });
  });

  it("app-schedules empty", async () => {
    await ways({ state: emptyState(listOf([]), NOW_ISO) }, ({ t }) => {
      expect(screen.getByText(t("No schedules yet", "Chưa có lịch chạy nào"))).toBeTruthy();
      expect(button(t("New schedule", "Lịch mới"))).toBeTruthy();
    });
  });

  it("app-schedules error", async () => {
    await ways({ state: errorState(failure) }, ({ t }) => {
      expect(screen.getByText(t("The schedules did not load", "Không tải được lịch chạy"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });

  it("app-schedules slow", async () => {
    await ways({ state: loadingState(true) }, ({ t }) => {
      expect(screen.getByText(t("Still working...", "Vẫn đang xử lý..."))).toBeTruthy();
    });
  });

  it("app-schedules large", async () => {
    const items = Array.from({ length: 120 }, (_, at) => row(SCOUT, `s${at}`, `Check ${String(at).padStart(3, "0")}`));
    await ways({ state: full(listOf(items)) }, ({ t }) => {
      expect(screen.getByText("Check 049")).toBeTruthy();
      expect(screen.queryByText("Check 050")).toBeNull();
      expect(screen.getByText(t("Showing 50 of 120", "Đang hiện 50/120"))).toBeTruthy();
      expect(button(t("Show 50 more", "Xem thêm 50"))).toBeTruthy();
    });
  });

  it("app-schedules realtime", async () => {
    const running = { ...WATCH, last_run: { run_id: "watch.live", status: "running" as const, started_at: NOW_ISO, finished_at: null } };
    await ways({ state: full(listOf([BRIEF, running])), change: { name: "Intraday check", status: "running" } }, ({ t }) => {
      expect(screen.getByText(t("Intraday check started a run", "Intraday check đã bắt đầu một lượt chạy"))).toBeTruthy();
      expect(screen.getByText(t("Running now", "Đang chạy"))).toBeTruthy();
    });
  });

  it("app-schedules stale", async () => {
    await ways({ state: errorState(failure, full(READY)) }, ({ t }) => {
      expect(screen.getByText(t("The schedules could not be refreshed", "Không làm mới được lịch chạy"))).toBeTruthy();
      expect(screen.getByText("Morning brief")).toBeTruthy();
    });
  });

  it("app-schedules turning-off", async () => {
    await ways({ flips: { "father:morning-brief": false } }, ({ t }) => {
      expect(toggle(t("Morning brief is on", "Morning brief đang bật")).props.accessibilityState.checked).toBe(false);
    });
  });

  it("app-schedules turned-off", async () => {
    await ways({ state: full(listOf([{ ...BRIEF, enabled: false, status: "paused", next_run_at: null }, WATCH])) }, ({ t }) => {
      expect(toggle(t("Morning brief is on", "Morning brief đang bật")).props.accessibilityState.checked).toBe(false);
      expect(lineOf("Morning brief")).toContain(t("Off", "Tắt"));
      expect(screen.getByText(t("2 schedules, 1 on", "2 lịch chạy, 1 đang bật"))).toBeTruthy();
    });
  });

  it("app-schedules switch-failed", async () => {
    await ways({ ui: { failure: { title: "Morning brief was not changed", text: failure.message, open: false } } }, ({ t }) => {
      expect(screen.getByText(t("Morning brief was not changed", "Chưa đổi được Morning brief"))).toBeTruthy();
      expect(toggle(t("Morning brief is on", "Morning brief đang bật")).props.accessibilityState.checked).toBe(true);
    });
  });

  it("app-schedules scheduler-paused", async () => {
    const paused = [BRIEF, WATCH].map((item) => ({ ...item, status: "scheduler-paused" as const, next_run_at: null }));
    await ways({ state: full(listOf(paused, { enabled: false, running: true })) }, ({ t }) => {
      expect(screen.getByText(t("All schedules are paused.", "Mọi lịch chạy đang tạm dừng."))).toBeTruthy();
      expect(button(t("Resume all", "Tiếp tục hết"))).toBeTruthy();
      expect(lineOf("Morning brief")).toContain(t("Waits: all schedules are paused", "Đang chờ: mọi lịch chạy đang tạm dừng"));
      // The schedule itself was not turned off.
      expect(toggle(t("Morning brief is on", "Morning brief đang bật")).props.accessibilityState.checked).toBe(true);
    });
  });

  it("app-schedules resume-all", async () => {
    await ways({ state: full(listOf([BRIEF], { enabled: false, running: true })), ui: { over: "resume-all" } }, ({ t }) => {
      expect(screen.getByText(t("Resume all schedules?", "Tiếp tục mọi lịch chạy?"))).toBeTruthy();
      expect(button(t("Cancel", "Hủy"))).toBeTruthy();
    });
  });

  it("app-schedules scheduler-stopped", async () => {
    await ways({ state: full(listOf([BRIEF], { enabled: true, running: false })) }, ({ t }) => {
      expect(screen.getByText(t("No scheduler is running, so schedules do not fire.", "Trình lập lịch không chạy, nên lịch chạy không được kích hoạt."))).toBeTruthy();
      expect(noButton(t("Resume all", "Tiếp tục hết"))).toBeNull();
    });
  });

  it("app-schedules filter", async () => {
    await ways({ ui: { over: "filter" } }, ({ t }) => {
      expect(screen.getByText(t("Filter schedules", "Lọc lịch chạy"))).toBeTruthy();
      expect(screen.getByText(t("All agents", "Mọi agent"))).toBeTruthy();
      expect(screen.getByText(t("Show", "Hiện"))).toBeTruthy();
    });
  });

  it("app-schedules filtered", async () => {
    await ways({ ui: { filters: { agent: "all", show: "look" } } }, () => {
      expect(screen.getByText("Data check")).toBeTruthy();
      expect(screen.queryByText("Morning brief")).toBeNull();
    });
  });

  it("app-schedules no-match", async () => {
    await ways({ ui: { query: "portfolio" } }, ({ t }) => {
      expect(screen.getByText(t("No schedule matches", "Không có lịch chạy nào khớp"))).toBeTruthy();
      expect(button(t("Show all schedules", "Hiện mọi lịch chạy"))).toBeTruthy();
    });
  });

  it("app-schedules open", async () => {
    await opened(BRIEF, ({ t, width }) => {
      expect(screen.getByLabelText(t("Its runs on a timeline", "Dòng thời gian của lịch chạy này"))).toBeTruthy();
      expect(button(t("Run now Morning brief", "Chạy ngay Morning brief"))).toBeTruthy();
      expect(screen.getAllByRole("switch", { name: t("Morning brief is on", "Morning brief đang bật") })).toHaveLength(width === PHONE ? 1 : 2);
      expect(screen.getByText("Write the brief of the day.")).toBeTruthy();
      expect(screen.getByText(t("Change or delete it on the PC.", "Đổi hoặc xóa nó trên PC."))).toBeTruthy();
    });
  });

  it("app-schedules open-command", async () => {
    const runs = [runInfo("c1", { kind: "command", schedule_id: "login", status: "ok", exit_code: 0, session_id: null, started_at: ago(600) })];
    await opened(LOGIN, ({ t }) => {
      expect(screen.getByText("broker-login")).toBeTruthy();
      expect(noButton(/Run now|Chạy ngay/)).toBeNull();
      expect(noToggle(/^Broker login/)).toBeNull();
      expect(screen.getByText(t("This one runs a command: turn it on or off, run it and change it on the PC.", "Lịch này chạy một câu lệnh: bật tắt, chạy và đổi nó trên PC."))).toBeTruthy();
    }, undefined, full(page(LOGIN, runs)));
  });

  it("app-schedules open-loading", async () => {
    await opened(BRIEF, ({ t }) => expect(screen.getByLabelText(t("Loading the schedule", "Đang tải lịch chạy"))).toBeTruthy(), undefined, loadingState());
  });

  it("app-schedules open-error", async () => {
    await opened(BRIEF, ({ t }) => {
      expect(screen.getByText(t("The schedule did not load", "Không tải được lịch chạy"))).toBeTruthy();
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    }, undefined, errorState(failure));
  });

  it("app-schedules open-run-now", async () => {
    await opened(BRIEF, ({ t }) => {
      expect(screen.getByText(t("Run Morning brief now?", "Chạy Morning brief ngay?"))).toBeTruthy();
      expect(button(t("Run", "Chạy"))).toBeTruthy();
    }, { asking: true });
  });

  it("app-schedules add", async () => {
    await adding({}, ({ t }) => {
      expect(screen.getByLabelText(t("Name", "Tên"))).toBeTruthy();
      expect(screen.getByLabelText(t("Task", "Nhiệm vụ"))).toBeTruthy();
      expect(toggle(t("Start paused", "Tạo ở trạng thái tạm dừng")).props.accessibilityState.checked).toBe(false);
      expect(button(t("Create", "Tạo"))).toBeTruthy();
    });
  });

  it("app-schedules add-filled", async () => {
    await adding(FILLED, ({ t }) => {
      expect(screen.getByLabelText(t("Name", "Tên")).props.value).toBe("Weekly review");
      expect(screen.getByText(t("Every Monday at 09:00 (UTC)", "Thứ Hai hằng tuần lúc 09:00 (UTC)"))).toBeTruthy();
      expect(screen.getAllByText(/^2026-12-|^2027-01-/)).toHaveLength(5);
    });
  });

  it("app-schedules add-refused", async () => {
    await adding({ ...FILLED, failure: { open: false, text: "The computer said no." } }, ({ t }) => {
      expect(screen.getByText(t("The schedule was not added", "Chưa thêm được lịch chạy"))).toBeTruthy();
      expect(screen.getByLabelText(t("Name", "Tên")).props.value).toBe("Weekly review");
      expect(button(t("Try again", "Thử lại"))).toBeTruthy();
    });
  });
});

it("asks before a schedule that runs often is added", async () => {
  const often = known({ ...FILLED, kind: "interval", every: "5" }, 288);
  await adding({ ...often, asking: true }, ({ t }) => {
    expect(screen.getByText(t("This runs 288 times a day. Add it?", "Lịch này chạy 288 lần một ngày. Thêm nó?"))).toBeTruthy();
    expect(button(t("No", "Không"))).toBeTruthy();
    expect(button(t("Add it", "Cứ thêm"))).toBeTruthy();
  });
});

it("says while a run goes on that leaving stops it, and offers Stop", async () => {
  await opened(BRIEF, ({ t }) => {
    expect(screen.getByText(t("Keep this page open until the run finishes; leaving stops it.", "Giữ trang này mở đến khi chạy xong; rời trang sẽ dừng lượt chạy."))).toBeTruthy();
    expect(button(t("Stop", "Dừng"))).toBeTruthy();
  }, { running: true });
});
