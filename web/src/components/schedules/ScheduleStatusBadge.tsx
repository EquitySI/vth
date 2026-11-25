import type { RunStatus, ScheduleStatus } from "../../api/schedules-types";
import { type MessageKey, useI18n } from "../../lib/i18n";
import { Badge } from "../ui";

type BadgeKind = "" | "up" | "down" | "accent" | "warn";

const SCHEDULE: Record<ScheduleStatus, { label: MessageKey; kind: BadgeKind }> = {
  active: { label: "schedules.status.active", kind: "up" },
  paused: { label: "schedules.status.paused", kind: "warn" },
  done: { label: "schedules.status.done", kind: "" },
  "bot-disabled": { label: "schedules.status.bot-disabled", kind: "" },
  "scheduler-paused": { label: "schedules.status.scheduler-paused", kind: "warn" },
};

const RUN: Record<RunStatus, { label: MessageKey; kind: BadgeKind }> = {
  running: { label: "schedules.run.running", kind: "accent" },
  ok: { label: "schedules.run.ok", kind: "up" },
  failed: { label: "schedules.run.failed", kind: "down" },
  timeout: { label: "schedules.run.timeout", kind: "down" },
  skipped: { label: "schedules.run.skipped", kind: "warn" },
};

/** The schedule status of Spec 32 10.3: Active, Paused, Done, Bot disabled, All paused. */
export function ScheduleStatusBadge({ status }: { status: ScheduleStatus }) {
  const { t } = useI18n();
  const meta = SCHEDULE[status];
  return <Badge kind={meta?.kind ?? ""}>{meta ? t(meta.label) : status}</Badge>;
}

/** The status of one run record (Spec 32 8.6). */
export function RunStatusBadge({ status }: { status: RunStatus }) {
  const { t } = useI18n();
  const meta = RUN[status];
  return <Badge kind={meta?.kind ?? ""}>{meta ? t(meta.label) : status}</Badge>;
}
