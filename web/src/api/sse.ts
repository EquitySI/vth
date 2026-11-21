import { useEffect, useState } from "react";

export interface JobView {
  state: string;
  percent: number;
  phase: string;
  label: string;
  /** The last progress event, for details such as chunks done or rows (downloads). */
  info: Record<string, unknown>;
  log: string[];
  result: Record<string, unknown> | null;
  error: { kind: string; message: string } | null;
}

const EMPTY: JobView = {
  state: "idle",
  percent: 0,
  phase: "",
  label: "",
  info: {},
  log: [],
  result: null,
  error: null,
};

const TERMINAL = ["succeeded", "failed", "cancelled"];

/** Follows a job through GET /jobs/{id}/events (server-sent events). */
export function useJobStream(jobId: string | null, onDone?: (view: JobView) => void): JobView {
  const [view, setView] = useState<JobView>(EMPTY);

  useEffect(() => {
    if (!jobId) {
      setView(EMPTY);
      return;
    }
    setView({ ...EMPTY, state: "queued" });
    const source = new EventSource(`/api/v1/jobs/${jobId}/events`);
    let latest: JobView = { ...EMPTY, state: "queued" };
    const update = (patch: Partial<JobView>) => {
      latest = { ...latest, ...patch };
      setView(latest);
    };
    const data = (e: Event) => JSON.parse((e as MessageEvent<string>).data) as Record<string, any>;
    source.addEventListener("state", (e) => {
      const d = data(e);
      update({ state: d.state });
      if (TERMINAL.includes(d.state)) {
        source.close();
        onDone?.(latest);
      }
    });
    source.addEventListener("progress", (e) => {
      const d = data(e);
      update({ percent: d.percent ?? latest.percent, phase: d.phase ?? "", label: d.label ?? "", info: d });
      if (d.phase !== "download" && d.label) update({ log: [...latest.log, `${d.phase}: ${d.label}`] });
    });
    source.addEventListener("log", (e) => update({ log: [...latest.log, data(e).message] }));
    source.addEventListener("result", (e) => update({ result: data(e) }));
    source.addEventListener("error", (e) => {
      if (e instanceof MessageEvent && e.data) update({ error: data(e).error });
    });
    return () => source.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  return view;
}
