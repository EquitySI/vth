import type { ScreenState } from "../../design/contract/common";
import type { JobRow } from "../../design/contract/workspace";
import { Notice, PopoverList, PopoverNote, PopoverRow, Skeleton, Text, type PopoverRowProps } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";

// The jobs of the PC (Spec 16 section 18.25), in the popover of the top bar's Jobs button.

const STATE: Record<JobRow["state"], PopoverRowProps["state"]> = {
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
  return (
    <PopoverList label="Jobs">
      {state.data.map((job) => (
        <PopoverRow
          key={job.id}
          title={job.label}
          state={STATE[job.state]}
          detail={jobDetail(job, now)}
          progress={job.state === "running" ? job.progress / 100 : undefined}
          fresh={fresh.includes(job.id)}
          action={
            job.state === "running" || job.state === "queued"
              ? { label: "Cancel", context: job.label, onPress: () => onCancel(job.id) }
              : job.link
                ? { label: "Open", context: job.label, onPress: () => onOpen(job.link ?? "/") }
                : undefined
          }
        />
      ))}
    </PopoverList>
  );
}
