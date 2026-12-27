import { useEffect, useState } from "react";
import { useConnection } from "../../connection/provider";
import { own } from "../../design/i18n";
import { useComputers } from "../app-shell/computers";
import { useActive } from "../shared/active";
import { useFlips } from "../shared/flips";
import { nowIso, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { toErrorView, useResource } from "../shared/resource";
import { useStillOpen, useTap, type Outcome } from "../shared/tap";
import { AddScheduleSheet } from "./AddScheduleSheet";
import { AppSchedulesView, initialSchedulesUi, type SchedulesFailure, type SchedulesUi } from "./AppSchedulesView";
import { PREVIEW_MS, addSchedule, emptyForm, nextStep, whenKey, whenOf, type ScheduleForm } from "./addSchedule";
import { SCHEDULES_MS, addressOf, keyOf, runChange, type RunChange } from "./appSchedules";
import type { ScheduleRow, SchedulesClient, SchedulesData } from "./client";

// The container of Schedules: the list, read when it opens, on return and every 15 s while it is in front; the switch of each
// row; Resume all, which asks first; and New schedule over it. The search and the filters outlive the screen.

export interface AppSchedulesProps {
  client: SchedulesClient;
  /** The key of the schedule that is open. */
  current?: string | undefined;
  /** New schedule is open (`?add=1`), for this agent when it names one. */
  adding: { agent: string } | null;
  /** Counts what was done to a schedule beside the list: the list reads again when it changes. */
  changes?: number | undefined;
  onOpen: (address: string) => void;
  onAdd: () => void;
  /** New schedule was closed. */
  onClose: () => void;
  /** A switch of the list changed the open schedule: its page reads again. */
  onSwitched: (key: string) => void;
}

/** The search and the filters as they were left, with the computer they are about: Back returns to the same list. */
let left: { computer: string; kept: Pick<SchedulesUi, "filters" | "query" | "pages"> } | null = null;

const failureOf = (outcome: Exclude<Outcome<unknown>, { is: "done" }>, title: string): SchedulesFailure => ({ title: outcome.is === "open" ? "Not confirmed" : title, text: outcome.text, open: outcome.is === "open" });

export function AppSchedules({ client, current, adding, changes = 0, onOpen, onAdd, onClose, onSwitched }: AppSchedulesProps) {
  const { state: link } = useConnection();
  const { current: here } = useComputers();
  const active = useActive();
  const { state, patch, refresh, retry } = useResource((signal) => client.list(signal), { now: nowIso, ...(active ? { refreshMs: SCHEDULES_MS } : {}) });
  useRefreshOnReturn(active, refresh);
  useRefreshOnLink(link === "connected", refresh);
  useEffect(() => {
    if (changes > 0) {
      refresh();
    }
  }, [changes, refresh]);
  const [ui, setUi] = useState<SchedulesUi>(() => (left?.computer === here ? { ...initialSchedulesUi, ...left?.kept } : initialSchedulesUi));
  const { filters, query, pages } = ui;
  useEffect(() => {
    left = here ? { computer: here, kept: { filters, query, pages } } : null;
  }, [here, filters, query, pages]);
  const put = (part: Partial<SchedulesUi>) => setUi((now) => ({ ...now, ...part }));

  // What started or ended since the read before.
  const [seen, setSeen] = useState<{ data: SchedulesData | null; change: RunChange | null }>({ data: null, change: null });
  if (state.data !== null && state.data !== seen.data) {
    setSeen({ data: state.data, change: runChange(seen.data, state.data) ?? seen.change });
  }

  const tap = useTap(refresh);
  const { flips, flip } = useFlips(tap);
  const toggle = async (item: ScheduleRow, on: boolean) => {
    put({ failure: null });
    const key = keyOf(item);
    const outcome = await flip(
      key,
      on,
      (request) => client.turn(item.bot_id, item.id, on, request),
      (saved) => {
        patch((data) => ({ ...data, items: data.items.map((one) => (keyOf(one) === key ? { ...one, ...saved } : one)) }));
        onSwitched(key);
      },
    );
    if (outcome !== null && outcome.is !== "done") {
      put({ failure: failureOf(outcome, `${own(item.name)} was not changed`) });
    }
  };
  const resumeAll = async () => {
    put({ resuming: true, failure: null });
    const outcome = await tap("resume-all", (request) => client.resumeAll(request));
    if (outcome === null) {
      return;
    }
    put({ resuming: false, over: null, failure: outcome.is === "done" ? null : failureOf(outcome, "The schedules were not resumed") });
    if (outcome.is === "done") {
      refresh();
    }
  };

  return (
    <>
      <AppSchedulesView
        state={state}
        ui={ui}
        flips={flips}
        change={seen.change}
        current={current}
        onUi={put}
        onRetry={state.data === null ? retry : refresh}
        onOpen={(item) => onOpen(addressOf(item))}
        onToggle={toggle}
        onAdd={onAdd}
        onResumeAll={resumeAll}
      />
      <AddPlace
        client={client}
        open={adding}
        agents={state.data?.agents ?? []}
        onReadAgain={refresh}
        onAdded={(made) => onOpen(addressOf(made))}
        onClose={onClose}
      />
    </>
  );
}

interface AddPlaceProps {
  client: SchedulesClient;
  open: { agent: string } | null;
  agents: SchedulesData["agents"];
  onReadAgain: () => void;
  onAdded: (made: { bot_id: string; id: string }) => void;
  onClose: () => void;
}

/** New schedule: what was typed is kept while the sheet is closed. */
function AddPlace({ client, open, agents, onReadAgain, onAdded, onClose }: AddPlaceProps) {
  const [form, setForm] = useState<ScheduleForm | null>(null);
  const [asked, setAsked] = useState(open);
  /** Counts the presses of Create after the next runs did not come: each asks for them again. */
  const [again, setAgain] = useState(0);
  // Opened from an agent's page it is for that agent, whatever was typed before.
  if (asked !== open) {
    setAsked(open);
  }
  if (open !== null && (form === null || (asked !== open && open.agent !== "" && open.agent !== form.agent))) {
    setForm(emptyForm(open.agent, ""));
  }
  const put = (part: Partial<ScheduleForm>) => setForm((now) => now && { ...now, ...part });
  const tap = useTap(onReadAgain);
  const stillOpen = useStillOpen();

  const wantsZone = open !== null && form !== null && form.zone === "";
  useEffect(() => {
    if (!wantsZone) {
      return undefined;
    }
    const controller = new AbortController();
    const start = (zone: string) => setForm((now) => (now?.zone === "" && !controller.signal.aborted ? { ...now, zone } : now));
    client.zone(controller.signal).then(start, () => start("UTC"));
    return () => controller.abort();
  }, [client, wantsZone]);

  // The next runs of the time in the form, asked for a moment after its last change.
  const wanted = open !== null && form !== null ? whenKey(whenOf(form)) : "";
  useEffect(() => {
    if (wanted === "") {
      return undefined;
    }
    const controller = new AbortController();
    const say = (preview: ScheduleForm["preview"]) => {
      if (!controller.signal.aborted) {
        setForm((now) => now && { ...now, preview });
      }
    };
    say({ is: "loading" });
    const timer = setTimeout(() => {
      client.preview(JSON.parse(wanted), controller.signal).then(
        (info) => say({ is: "known", of: wanted, info }),
        (error: unknown) => say({ is: "refused", text: toErrorView(error).message }),
      );
    }, PREVIEW_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [client, wanted, again]);

  if (open === null || form === null) {
    return null;
  }
  const save = async (said: boolean) => {
    const step = nextStep(form, said);
    if (step.is === "fix") {
      put({ tried: true, asking: false });
      if (form.preview.is === "refused") {
        setAgain((count) => count + 1);
      }
      return;
    }
    if (step.is === "ask") {
      put({ asking: true });
      return;
    }
    if (step.is === "wait") {
      return;
    }
    put({ sending: true, asking: false, failure: null });
    const outcome = await addSchedule(tap, client, step, form.failure?.open ?? false);
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      onReadAgain();
      setForm(null);
      if (stillOpen()) {
        onAdded(outcome.value);
      }
      return;
    }
    put({ sending: false, failure: { open: outcome.is === "open", text: outcome.text } });
  };
  return <AddScheduleSheet form={form} agents={agents} onField={put} onSave={save} onClose={onClose} />;
}

