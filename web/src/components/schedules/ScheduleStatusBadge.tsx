import type { RunStatus, ScheduleStatus } from "../../api/schedules-types";
import { Badge } from "../ui";

type BadgeKind = "" | "up" | "down" | "accent" | "warn";

const SCHEDULE: Record<ScheduleStatus, { label: string; kind: BadgeKind }> = {
  active: { label: "Active", kind: "up" },
  paused: { label: "Paused", kind: "warn" },
  done: { label: "Done", kind: "" },
  "bot-disabled": { label: "Bot disabled", kind: "" },
  "scheduler-paused": { label: "All paused", kind: "warn" },
};

const RUN: Record<RunStatus, { label: string; kind: BadgeKind }> = {
  running: { label: "Running", kind: "accent" },
  ok: { label: "Ok", kind: "up" },
  failed: { label: "Failed", kind: "down" },
  timeout: { label: "Timeout", kind: "down" },
  skipped: { label: "Skipped", kind: "warn" },
};

/** The schedule status of Spec 32 10.3: Active, Paused, Done, Bot disabled, All paused. */
export function ScheduleStatusBadge({ status }: { status: ScheduleStatus }) {
  const meta = SCHEDULE[status] ?? { label: status, kind: "" as BadgeKind };
  return <Badge kind={meta.kind}>{meta.label}</Badge>;
}

/** The status of one run record (Spec 32 8.6). */
export function RunStatusBadge({ status }: { status: RunStatus }) {
  const meta = RUN[status] ?? { label: status, kind: "" as BadgeKind };
  return <Badge kind={meta.kind}>{meta.label}</Badge>;
}
