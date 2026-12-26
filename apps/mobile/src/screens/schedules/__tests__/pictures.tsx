import { screen } from "@testing-library/react-native";
import type { ReactNode } from "react";
import type { RunInfo } from "../../../api/types";
import { ApiError, type ScreenState } from "../../../design/contract/common";
import { noop } from "../../../design/primitives/__tests__/harness";
import { BesideList, useBeside } from "../../shared/BesideList";
import { runInfo, schedule } from "../../shared/__tests__/botsPc";
import { Frame, NOW, NOW_ISO, ago, inEveryWay, textOf, type Way } from "../../shared/__tests__/states";
import { fullState } from "../../shared/state";
import { AddScheduleSheet } from "../AddScheduleSheet";
import { AppSchedulesView, initialSchedulesUi, type AppSchedulesViewProps, type SchedulesUi } from "../AppSchedulesView";
import { ScheduleDetailView, initialScheduleUi, type ScheduleDetailUi } from "../ScheduleDetailView";
import { emptyForm, whenKey, whenOf, type ScheduleForm } from "../addSchedule";
import type { SchedulePage, ScheduleRow, SchedulesData } from "../client";

// What the states of Schedules are drawn with: the list, one schedule over it or beside it, and New schedule.

const later = (minutes: number): string => new Date(NOW.getTime() + minutes * 60_000).toISOString();
export const row = (agent: [string, string], id: string, name: string, over: Partial<ScheduleRow> = {}): ScheduleRow => ({
  ...schedule(id, { bot_id: agent[0], name, trigger_text: "Every weekday at 08:00 (UTC)", next_run_at: later(180), last_run: { run_id: `${id}.1`, status: "ok", started_at: ago(600), finished_at: ago(598) } }),
  bot_name: agent[1],
  ...over,
});
export const CHIEF: [string, string] = ["father", "Chief of staff"];
export const SCOUT: [string, string] = ["scout", "Scout"];

export const BRIEF = row(CHIEF, "morning-brief", "Morning brief", { prompt: "Write the brief of the day." });
export const LOGIN = row(CHIEF, "login", "Broker login", { kind: "command", command: "broker-login", prompt: null });
export const WATCH = row(SCOUT, "watch", "Intraday check", { trigger_text: "Every 30 minutes", next_run_at: later(20) });
export const DATA = row(SCOUT, "data", "Data check", { last_run: { run_id: "data.1", status: "failed", started_at: ago(60), finished_at: ago(59) } });
export const REVIEW = row(SCOUT, "review", "Friday review", { enabled: false, status: "paused", next_run_at: null });
export const ONCE = row(SCOUT, "once", "Index change", { trigger_text: "Once on 2026-12-01 at 09:00 (UTC)", status: "done", next_run_at: null });

export const listOf = (items: ScheduleRow[], scheduler = { enabled: true, running: true }): SchedulesData => ({ scheduler, items, agents: [{ id: "scout", name: "Scout" }] });
export const READY = listOf([BRIEF, LOGIN, WATCH, DATA, REVIEW, ONCE]);
export const full = <T,>(data: T): ScreenState<T> => fullState(data, NOW_ISO);
export const failure = new ApiError({ code: "NETWORK", message: "The computer did not answer.", problems: [], retryable: true, command: null }).view;

const HINT = { icon: "calendar", title: "No schedule is open", text: "Tap one to see its runs and its task here." } as const;

export type Draw = Partial<Omit<AppSchedulesViewProps, "ui">> & { ui?: Partial<SchedulesUi>; detail?: ReactNode; over?: ReactNode };
export type Check = (way: Way & { t: (en: string, vi: string) => string }) => void | Promise<void>;

/** Schedules in the app's shell. */
export function schedulesPicture({ ui, detail, over, ...props }: Draw = {}) {
  const list = (
    <AppSchedulesView state={full(READY)} ui={{ ...initialSchedulesUi, ...ui }} flips={{}} change={null} onUi={noop} onRetry={noop} onOpen={noop} onToggle={noop} onAdd={noop} onResumeAll={noop} {...props} />
  );
  return (
    <Frame address="/agents/schedules">
      <BesideList list={list} detail={detail} hint={HINT} />
      {over}
    </Frame>
  );
}

export const ways = (draw: Draw, check: Check, data?: unknown) =>
  inEveryWay(schedulesPicture(draw), (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }), {
    data: [READY, draw.state?.data, draw.change, data],
  });

export const button = (name: string | RegExp) => screen.getByRole("button", { name });
export const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
export const toggle = (name: string | RegExp) => screen.getByRole("switch", { name });
export const noToggle = (name: string | RegExp) => screen.queryByRole("switch", { name });

/** A row of the list as a person reads it. */
export const lineOf = (title: string): string => {
  const found = screen.getAllByRole("button").filter((element) => textOf(element).includes(title));
  return textOf(found[0]!);
};

export const RUNS: RunInfo[] = [
  runInfo("r3", { schedule_id: "morning-brief", status: "ok", started_at: ago(600), session_id: "s_3", duration_ms: 42_000 }),
  runInfo("r2", { schedule_id: "morning-brief", status: "failed", started_at: ago(2_040), session_id: null, error: { code: "HARNESS", message: "The harness exited with code 1." } }),
  runInfo("r1", { schedule_id: "morning-brief", status: "skipped", reason: "missed", started_at: ago(3_480), session_id: null }),
];
export const page = (item: ScheduleRow, runs: SchedulePage["runs"] = RUNS): SchedulePage => ({ detail: { ...item, next_runs: item.next_run_at ? [item.next_run_at, later(1_620)] : [] }, runs });

export function Detail({ state, ui }: { state: ScreenState<SchedulePage>; ui?: Partial<ScheduleDetailUi> }) {
  const beside = useBeside();
  return <ScheduleDetailView state={state} ui={{ ...initialScheduleUi, ...ui }} onBack={beside ? undefined : noop} onRetry={noop} onUi={noop} onToggle={noop} onRun={noop} onStop={noop} onOpenChat={noop} />;
}
/** One schedule, over the list or beside it. */
export const schedulePicture = (item: ScheduleRow = BRIEF) =>
  schedulesPicture({ current: `${item.bot_id}:${item.id}`, detail: <Detail state={full(page(item))} /> });
export const opened = (item: ScheduleRow, check: Check, ui?: Partial<ScheduleDetailUi>, state = full(page(item))) =>
  ways({ current: `${item.bot_id}:${item.id}`, detail: <Detail state={state} {...(ui ? { ui } : {})} /> }, check, [state.data, ui]);

const addSheet = (form: ScheduleForm) => <AddScheduleSheet form={form} agents={[{ id: "scout", name: "Scout" }]} onField={noop} onSave={noop} onClose={noop} />;
export const addingPicture = (over: Partial<ScheduleForm> = {}) => schedulesPicture({ over: addSheet({ ...emptyForm("", "UTC"), ...over }) });
export const adding = (over: Partial<ScheduleForm>, check: Check) => {
  const form = { ...emptyForm("", "UTC"), ...over };
  return ways({ over: addSheet(form) }, check, [form, ["Asia/Ho_Chi_Minh"]]);
};
export const known = (form: ScheduleForm, runs = 1): ScheduleForm => ({
  ...form,
  preview: { is: "known", of: whenKey(whenOf(form)), info: { trigger: BRIEF.trigger, trigger_text: "Every Monday at 09:00 (UTC)", fires_per_day: runs, next_runs: [1, 2, 3, 4, 5].map((week) => later(week * 10_080)) } },
});
export const FILLED = known({ ...emptyForm("scout", "UTC"), name: "Friday review", task: "Review the runs of this week.", repeat: "weekly", days: ["mon"], time: "09:00" });
