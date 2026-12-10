/** The `vth` commands of the paper area: one function per command the UI uses. */
import { flag, run } from "./cli";
import { type DoneHook, startJob } from "./jobs";
import type { LiveDrift, PaperStatus } from "./paper-types";

type Obj = Record<string, unknown>;
const json = (v: unknown) => JSON.stringify(v);
const nonEmpty = (o?: Obj) => !!o && Object.keys(o).length > 0;

export * from "./paper-types";

// -- paper trading ----------------------------------------------------------------------------

export const paperStatus = () => run<PaperStatus>(["paper", "status"]);

export const paperControl = (action: "pause" | "resume" | "stop", flatten = false) =>
  run<PaperStatus>(["paper", action, ...flag("flatten", flatten)]);

export const paperTable = (name: "equity" | "fills" | "decisions" | "events", limit = 500) =>
  run<{ name: string; columns: Record<string, (string | number | null)[]> }>(["paper", "table", "--limit", limit, "--", name]);

export const liveDrift = (account: string, thresholdBps: number) =>
  run<LiveDrift>(["live", "drift", account, "--threshold-bps", thresholdBps]);

export const startPaper = (
  b: { alpha: string; dataset: string; profile: string; maxOrderValue: number; follow: boolean; newSession: boolean; risk?: Obj },
  onDone?: DoneHook,
) =>
  startJob(
    "paper",
    `paper ${b.alpha}`,
    [
      "paper", "start", "--alpha", b.alpha, "--feed", `dataset:${b.dataset}${b.follow ? ":follow" : ""}`,
      "--profile", b.profile, "--max-order-value", b.maxOrderValue, ...flag("new-session", b.newSession),
      ...(nonEmpty(b.risk) ? ["--risk", json(b.risk)] : []),
    ],
    { meta: { dataset_id: b.dataset }, onDone },
  );
