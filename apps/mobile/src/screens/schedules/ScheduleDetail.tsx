import { useEffect, useRef, useState } from "react";
import { chatAddress } from "../chat/context";
import { useActive } from "../shared/active";
import { nowIso, useRefreshOnReturn } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { useTap } from "../shared/tap";
import { ScheduleDetailView, initialScheduleUi, type ScheduleDetailUi } from "./ScheduleDetailView";
import type { SchedulesClient } from "./client";

// The container of one schedule: loads it with its latest runs, turns it on and off, and runs it now once the person has said
// yes. The page stays with the run until it ends: Stop and leaving the page end it.

export interface ScheduleDetailProps {
  client: SchedulesClient;
  agent: string;
  id: string;
  navigate: (address: string) => void;
  /** Left out beside the list. */
  onBack?: (() => void) | undefined;
  /** Counts what the list beside it did to this schedule: the page reads again when it changes. */
  switched: number;
  /** The schedule was changed here: the list beside it reads again. */
  onChanged: () => void;
}

export function ScheduleDetail({ client, agent, id, navigate, onBack, switched, onChanged }: ScheduleDetailProps) {
  const [ui, setUi] = useState<ScheduleDetailUi>(initialScheduleUi);
  const put = (part: Partial<ScheduleDetailUi>) => setUi((now) => ({ ...now, ...part }));
  const { state, patch, refresh, retry } = useResource((signal) => client.page(agent, id, signal), { now: nowIso });
  useRefreshOnReturn(useActive(), refresh);
  useEffect(() => {
    if (switched > 0) {
      refresh();
    }
  }, [switched, refresh]);
  const tap = useTap(refresh);
  const run = useRef<AbortController | null>(null);
  useEffect(() => () => run.current?.abort(), []);

  const toggle = async (on: boolean) => {
    put({ switching: on, failure: null });
    const outcome = await tap("switch", (request) => client.turn(agent, id, on, request));
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      patch((page) => ({ ...page, detail: { ...page.detail, ...outcome.value } }));
      refresh();
      onChanged();
    }
    put({ switching: null, failure: outcome.is === "done" ? null : { title: outcome.is === "open" ? "Not confirmed" : "The schedule was not changed", text: outcome.text, open: outcome.is === "open" } });
  };

  const start = async () => {
    const stop = new AbortController();
    const outcome = await tap("run", async (request) => {
      run.current = stop;
      put({ asking: false, running: true, failure: null });
      await client.runNow(agent, id, stop.signal, request);
    });
    if (outcome === null) {
      return;
    }
    refresh();
    onChanged();
    // A run that was stopped here has ended as asked.
    const failure = outcome.is === "done" || stop.signal.aborted ? null : { title: outcome.is === "open" ? "Not confirmed" : "Run now was refused", text: outcome.text, open: outcome.is === "open" };
    put({ running: false, failure });
  };

  return (
    <ScheduleDetailView
      state={state}
      ui={ui}
      onBack={onBack}
      onRetry={state.data === null ? retry : refresh}
      onUi={put}
      onToggle={toggle}
      onRun={start}
      onStop={() => run.current?.abort()}
      onOpenChat={(session) => navigate(chatAddress(session))}
    />
  );
}
