import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import {
  NO_SCHEDULE_FILTERS,
  withRun,
  type ScheduleDetail as ScheduleDetailData,
  type ScheduleItem,
  type SchedulesApi,
  type SchedulesFilters,
  type TriggerInput,
} from "../../design/contract/schedules";
import { ListDetail, PaneProvider, useDevice } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { RunsView, DEFAULT_RUNS_FILTERS, type RunsFilters } from "./RunsView";
import { ScheduleDetail } from "./ScheduleDetail";
import { ScheduleForm } from "./ScheduleForm";
import { SchedulesView, type ScheduleChange } from "./SchedulesView";
import { NO_NODES } from "./RunsOnField";
import { ON_MAIN } from "./node";
import { useScheduleNodes, type NodesRead } from "./useNodes";
import { jobPage } from "../workers/jobs/jobs";
import { workerAddress } from "../workers/workers";
import { NO_COMMANDS, NO_PREVIEW, emptyForm, formOf, formProblems, initialSchedulesUi, inputOfForm, isFiltered, previewOk, schedulesReducer, triggerOfForm } from "./schedules";
import { runsAddress, scheduleAddress, splitSchedule, SCHEDULES_ADDRESS as LIST } from "./addresses";

// The container of S-23: the schedules (`/schedules`, filters in the query), their runs (`/schedules/runs`)
// and one schedule (`?schedule=<agent>:<name>`, Spec 16 section 13.2). It loads what the view needs, applies the runs the scheduler reports while the page is open,
// and runs Pause, Resume, Run now, Pause all and the New and Edit form. It gets the API and the clock as props, so
// it never imports a mock.

export interface SchedulesProps {
  api: SchedulesApi;
  /** Reads the main and its workers. */
  nodes: NodesRead;
  now: () => string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The open schedule, `<agent>:<name>` (or `<bot>/<id>` of an older link). */
  selected?: string | undefined;
  /** The filters of the address; a filter at its default is left out of it. */
  filters?: SchedulesFilters | undefined;
  onFilter?: ((change: Partial<SchedulesFilters>) => void) | undefined;
  /** The timezone a new schedule starts with: the browser's. */
  timezone?: string | undefined;
}

export interface RunsProps {
  api: SchedulesApi;
  nodes: NodesRead;
  now: () => string;
  navigate: (address: string) => void;
  /** What the address asks for: range, bot and state. */
  filters?: RunsFilters | undefined;
}

const chatAddress = (session: string): string => `/chat?session=${encodeURIComponent(session)}`;

/** The list and the board read again this often while open, with no mark (Spec 16 section 17.6). */
const REREAD_MS = 30_000;

/** The Runs view: the board of the range and bot; the state filter works on what is loaded. */
export function Runs({ api, nodes, now, navigate, filters = DEFAULT_RUNS_FILTERS }: RunsProps) {
  const board = useResource((signal) => api.board(filters.range, filters.bot, filters.state === "all" ? null : filters.state, signal), { now, refreshMs: REREAD_MS });
  const [pages, setPages] = useState({ rows: 0, runs: 0 });
  const { refresh } = board;
  const key = `${filters.range}:${filters.bot ?? ""}:${filters.state}`;
  const loaded = useRef(key);
  useEffect(() => {
    if (loaded.current !== key) {
      loaded.current = key;
      refresh();
    }
  }, [key, refresh]);
  useEffect(() => api.subscribe(() => refresh()), [api, refresh]);
  const known = useScheduleNodes(nodes, board.state.data?.runs.some((run) => run.node_id !== null) ? "none" : null);
  return (
    <RunsView
      state={board.state}
      filters={filters}
      pages={pages}
      onFilter={(change) => {
        setPages({ rows: 0, runs: 0 });
        navigate(runsAddress({ ...filters, ...change }));
      }}
      onMore={(what) => setPages((earlier) => ({ ...earlier, [what]: earlier[what] + 1 }))}
      onRetry={board.retry}
      onLog={api.log}
      nodes={known}
      onOpenNode={(node) => navigate(workerAddress(node))}
      onOpenJob={(job) => navigate(jobPage(job))}
      onView={(view) => navigate(view === "runs" ? runsAddress(filters) : LIST)}
      onOpenSession={(session) => navigate(chatAddress(session))}
      onOpenSchedule={(bot, id) => navigate(scheduleAddress(bot, id))}
    />
  );
}

export function Schedules({ api, nodes, now, navigate, selected, filters = NO_SCHEDULE_FILTERS, onFilter, timezone = "UTC" }: SchedulesProps) {
  const { platform, widthClass } = useDevice();
  const [state, dispatch] = useReducer(schedulesReducer, initialSchedulesUi);
  // The filters are the address's, not the reducer's.
  const ui = { ...state, filters };
  const list = useResource((signal) => api.list(filters, signal), {
    now,
    isEmpty: (view) => view.items.length === 0 && !isFiltered(filters),
    refreshMs: REREAD_MS,
  });
  const { patch, refresh } = list;
  const known = useScheduleNodes(nodes, list.state.data?.items.some((item) => item.on !== ON_MAIN) ? "none" : null, list.state.fetched_at);
  const [changes, setChanges] = useState<ScheduleChange[]>([]);
  const [harnesses, setHarnesses] = useState<string[]>([]);
  const [seen, setSeen] = useState(0);
  // A saved edit loads the open schedule again.
  const [saved, setSaved] = useState(0);
  const open = splitSchedule(selected);
  const openKey = open ? `${open.bot}:${open.id}` : undefined;

  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    refresh();
  }, [filters.bot, filters.status, refresh]);

  const onEvent = useEffectEvent((event: Parameters<Parameters<SchedulesApi["subscribe"]>[0]>[0]) => {
    const item = list.state.data?.items.find((entry) => entry.bot_id === event.bot_id && entry.id === event.schedule_id);
    patch((view) => ({
      ...view,
      items: view.items.map((entry) =>
        entry.bot_id === event.bot_id && entry.id === event.schedule_id
          ? { ...withRun(entry, event.run), next_run_at: event.next_run_at }
          : entry,
      ),
    }));
    setChanges((earlier) => [...earlier, { bot_name: item?.bot_name ?? event.bot_id, name: item?.name ?? event.schedule_id, status: event.run.status, at: event.run.started_at }]);
    if (openKey === `${event.bot_id}:${event.schedule_id}`) {
      setSeen((count) => count + 1);
    }
  });
  useEffect(() => api.subscribe(onEvent), [api]);

  // The next runs of the trigger in the form, asked for 400 ms after the last change to it (Spec 32 section 12.4).
  const triggerKey = JSON.stringify(ui.form ? triggerOfForm(ui.form) : null);
  const formOpen = ui.form !== null;
  useEffect(() => {
    if (!formOpen) {
      return undefined;
    }
    const trigger = JSON.parse(triggerKey) as TriggerInput | null;
    if (trigger === null) {
      dispatch({ type: "preview", preview: NO_PREVIEW });
      return undefined;
    }
    const controller = new AbortController();
    dispatch({ type: "preview", preview: { ...NO_PREVIEW, status: "loading" } });
    const timer = setTimeout(() => {
      api.preview(trigger, controller.signal).then(
        (preview) => dispatch({ type: "preview", preview: previewOk(preview) }),
        (error: unknown) => {
          if (!controller.signal.aborted) {
            dispatch({ type: "preview", preview: { status: "error", text: "", times: [], message: toErrorView(error).message } });
          }
        },
      );
    }, 400);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, triggerKey, formOpen]);

  // The registered commands of the form's agent, read when What runs is Command and again at Check again.
  const commandsBot = ui.form?.scheduleKind === "command" && ui.form.bot !== "" ? ui.form.bot : null;
  const commandReads = ui.form?.commandReads ?? 0;
  useEffect(() => {
    if (commandsBot === null) {
      return undefined;
    }
    const controller = new AbortController();
    dispatch({ type: "commands", commands: { ...NO_COMMANDS, status: "loading" } });
    api.commands(commandsBot, controller.signal).then(
      (items) => !controller.signal.aborted && dispatch({ type: "commands", commands: { status: "ok", items, message: "" } }),
      (error: unknown) => !controller.signal.aborted && dispatch({ type: "commands", commands: { status: "error", items: [], message: toErrorView(error).message } }),
    );
    return () => controller.abort();
  }, [api, commandsBot, commandReads]);

  // The main and its workers for Runs on, each worker asked now whether it takes a command, when What runs is Command.
  const commandForm = ui.form?.scheduleKind === "command";
  useEffect(() => {
    if (!commandForm) {
      return undefined;
    }
    let open = true;
    dispatch({ type: "nodes", nodes: { ...NO_NODES, status: "loading" } });
    nodes("all").then(
      (answer) => open && dispatch({ type: "nodes", nodes: { status: "ok", nodes: answer, message: "" } }),
      (error: unknown) => open && dispatch({ type: "nodes", nodes: { status: "error", nodes: null, message: error instanceof Error ? error.message : "The main did not answer." } }),
    );
    return () => {
      open = false;
    };
  }, [nodes, commandForm]);

  const loadHarnesses = () => {
    if (harnesses.length === 0) {
      api.harnesses().then(setHarnesses, () => undefined);
    }
  };

  const upsert = (saved: ScheduleDetailData) =>
    patch((view) => {
      const exists = view.items.some((item) => item.bot_id === saved.bot_id && item.id === saved.id);
      const items = exists ? view.items.map((item) => (item.bot_id === saved.bot_id && item.id === saved.id ? saved : item)) : [...view.items, saved];
      return { ...view, items, total: items.length };
    });

  const save = () => {
    const form = ui.form;
    if (!form) {
      return;
    }
    const problems = formProblems(form);
    const input = inputOfForm(form);
    if (problems.length > 0 || input === null) {
      dispatch({ type: "formRefused", error: { code: "USAGE", message: "Check the fields.", problems, retryable: false, command: null } });
      return;
    }
    dispatch({ type: "sending" });
    api.save(input, form.base).then(
      (schedule) => {
        upsert(schedule);
        setSaved((count) => count + 1);
        dispatch({ type: "closeForm" });
        navigate(scheduleAddress(schedule.bot_id, schedule.id));
      },
      (error: unknown) => dispatch({ type: "formRefused", error: toErrorView(error) }),
    );
  };

  const pauseAll = (all: "pause" | "resume") => {
    dispatch({ type: "busy" });
    (all === "pause" ? api.pauseAll() : api.resumeAll()).then(
      () => {
        dispatch({ type: "done" });
        refresh();
      },
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  const edit = (schedule: ScheduleDetailData) => {
    loadHarnesses();
    dispatch({ type: "openForm", form: formOf(schedule) });
  };

  const toggle = (item: ScheduleItem, on: boolean) => {
    return (on ? api.resume(item.bot_id, item.id) : api.pause(item.bot_id, item.id)).then(upsert, (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }));
  };

  const runNow = (item: ScheduleItem) => {
    dispatch({ type: "run", key: `${item.bot_id}:${item.id}` });
    api.run(item.bot_id, item.id).then(
      (run) => {
        dispatch({ type: "ran" });
        patch((data) => ({ ...data, items: data.items.map((entry) => (entry.bot_id === item.bot_id && entry.id === item.id ? withRun(entry, run) : entry)) }));
        const session = run.session_id;
        setChanges((earlier) => [
          ...earlier,
          { bot_name: item.bot_name, name: item.name, status: run.status, at: run.started_at, onOpenChat: session ? () => navigate(chatAddress(session)) : undefined },
        ]);
      },
      (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
    );
  };

  const form = {
    onField: (change: Parameters<Parameters<typeof SchedulesView>[0]["form"]["onField"]>[0]) => dispatch({ type: "field", change }),
    onSave: save,
    onClose: () => dispatch({ type: "closeForm" }),
  };

  const view = (compact: boolean) => (
    <SchedulesView
      state={list.state}
      ui={ui}
      changes={changes}
      compact={compact}
      active={openKey}
      harnesses={harnesses}
      nodes={known}
      onRetry={list.retry}
      onFilter={(change) => {
        dispatch({ type: "filter", change: {} });
        onFilter?.(change);
      }}
      onClearFilters={() => {
        dispatch({ type: "filter", change: {} });
        onFilter?.(NO_SCHEDULE_FILTERS);
      }}
      onMore={() => dispatch({ type: "more" })}
      onOpen={(item) => navigate(scheduleAddress(item.bot_id, item.id))}
      onView={(next) => navigate(next === "runs" ? runsAddress(DEFAULT_RUNS_FILTERS) : LIST)}
      onToggle={toggle}
      onRun={runNow}
      onEdit={(item) => api.show(item.bot_id, item.id).then(edit, (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }))}
      onAskPauseAll={() => dispatch({ type: "ask", confirm: { kind: "pause-all" } })}
      onAskResumeAll={() => dispatch({ type: "ask", confirm: { kind: "resume-all" } })}
      onConfirm={() => pauseAll(ui.confirm?.kind === "pause-all" ? "pause" : "resume")}
      onCancel={() => dispatch({ type: "cancel" })}
      onDismiss={() => dispatch({ type: "dismiss" })}
      onNew={() => {
        loadHarnesses();
        dispatch({ type: "openForm", form: emptyForm(filters.bot ?? "", timezone) });
      }}
      form={form}
    />
  );

  const detail = (back: boolean) =>
    open ? (
      <ScheduleDetail
        key={`${openKey}:${saved}`}
        api={api}
        nodes={nodes}
        now={now}
        bot={open.bot}
        id={open.id}
        form={ui.form && platform === "pc" ? <ScheduleForm form={ui.form} bots={list.state.data?.bots ?? []} harnesses={harnesses} {...form} /> : null}
        confirmRun={platform === "app"}
        refreshToken={seen}
        onBack={back ? () => navigate(LIST) : undefined}
        onChanged={upsert}
        onDeleted={() => {
          refresh();
          navigate(LIST);
        }}
        onEdit={edit}
        onOpenSession={(sessionId) => navigate(chatAddress(sessionId))}
        onOpenNode={(node) => navigate(workerAddress(node))}
        onOpenJob={(job) => navigate(jobPage(job))}
      />
    ) : undefined;

  if (!open) {
    return view(false);
  }
  if (platform === "pc" || widthClass === "phone") {
    return detail(true);
  }
  return <ListDetail widthClass={widthClass} list={<PaneProvider focused={false}>{view(true)}</PaneProvider>} detail={detail(false)} />;
}
