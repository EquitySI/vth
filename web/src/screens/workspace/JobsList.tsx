import type { ScreenState } from "../../design/contract/common";
import type { JobRow } from "../../design/contract/workspace";
import { CellLink, CellText, DataTable, Notice, PopoverNote, Skeleton, StatusChip, Text, type DataColumn, type StatusTone } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";

// The jobs of the PC (Spec 16 section 18.25), in the popover of the top bar's Jobs button: a table of the job, its
// state, its progress or why it ended, and Cancel or Open.

const STATE: Record<JobRow["state"], { word: string; tone: StatusTone }> = {
  queued: { word: "Queued", tone: "muted" },
  running: { word: "Running", tone: "info" },
  succeeded: { word: "Done", tone: "success" },
  failed: { word: "Failed", tone: "danger" },
  cancelled: { word: "Cancelled", tone: "muted" },
};

export interface JobsListProps {
  state: ScreenState<JobRow[]>;
  /** Rows that arrived while the app was open: marked New. */
  fresh?: readonly string[] | undefined;
  onOpen: (address: string) => void;
  onCancel: (id: string) => void;
  onRetry: () => void;
}

/** "37% · started 1 h ago", why it failed, or when it ended. */
export function jobDetail(job: JobRow, now: Date): string {
  if (job.error) {
    return job.error.message;
  }
  if (job.state === "running") {
    return `${job.progress}% · started ${formatAgo(job.started, now)}`;
  }
  return job.finished ? formatAgo(job.finished, now) : `asked ${formatAgo(job.started, now)}`;
}

export function JobsList({ state, fresh = [], onOpen, onCancel, onRetry }: JobsListProps) {
  const now = useNow();
  if (state.status === "loading") {
    return (
      <PopoverNote>
        <Skeleton label="Loading jobs" shape="table" rows={3} slow={state.slow} />
      </PopoverNote>
    );
  }
  if (state.status === "error" || !state.data) {
    return (
      <PopoverNote>
        <Notice tone="danger" title="Jobs did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The jobs list did not answer."}
        </Notice>
      </PopoverNote>
    );
  }
  if (state.data.length === 0) {
    return (
      <PopoverNote>
        <Text tone="muted">No jobs.</Text>
      </PopoverNote>
    );
  }
  const columns: DataColumn<JobRow>[] = [
    { id: "job", label: "Job", priority: 1, minWidth: 150, primary: true, title: (job) => job.label, render: (job) => <CellText strong>{job.label}</CellText> },
    {
      id: "state",
      label: "State",
      priority: 1,
      width: 130,
      render: (job) => <StatusChip label={fresh.includes(job.id) ? `New · ${STATE[job.state].word}` : STATE[job.state].word} tone={STATE[job.state].tone} />,
    },
    {
      id: "detail",
      label: "Progress",
      priority: 2,
      width: 180,
      title: (job) => jobDetail(job, now),
      render: (job) => <CellText tone={job.error ? "danger" : "muted"}>{jobDetail(job, now)}</CellText>,
    },
    {
      id: "action",
      label: "Action",
      priority: 1,
      width: 84,
      render: (job, cell) =>
        job.state === "running" || job.state === "queued" ? (
          <CellLink label={`Cancel ${job.label}`} tab={cell.tab} onPress={() => onCancel(job.id)}>
            Cancel
          </CellLink>
        ) : job.link ? (
          <CellLink label={`Open ${job.label}`} tab={cell.tab} onPress={() => onOpen(job.link ?? "/")}>
            Open
          </CellLink>
        ) : null,
    },
  ];
  return <DataTable label="Jobs" columns={columns} rows={state.data} rowKey={(job) => job.id} fresh={(job) => fresh.includes(job.id)} footer={{ total: state.data.length, noun: "jobs" }} />;
}
