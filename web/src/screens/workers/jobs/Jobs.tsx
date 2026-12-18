import { useState } from "react";
import type { JobsListAnswer, JobsPagesApi } from "../../../design/contract/workers";
import { useResource } from "../../shared/resource";
import type { JobsAddress } from "./jobs";
import { JobsView } from "./JobsView";
import { useMainLink } from "../mainLink";

// All jobs as a container: reads `jobs list` (every 2 s while it ticks) and keeps the search; the filter is the address.

export interface JobsProps {
  api: JobsPagesApi;
  now: () => string;
  address: JobsAddress;
  refreshMs?: number | undefined;
  onAddress: (address: JobsAddress, options?: { replace?: boolean }) => void;
  onOpen: (id: string) => void;
  onWorkers: () => void;
}

/** The jobs whose state or attempts changed between two reads. */
export function changedJobs(before: JobsListAnswer | null, after: JobsListAnswer): string[] {
  if (!before) {
    return [];
  }
  return after.jobs
    .filter((one) => {
      const was = before.jobs.find((other) => other.id === one.id);
      return !was || was.state !== one.state || was.attempts.length !== one.attempts.length;
    })
    .map((one) => one.id);
}

export function Jobs({ api, now, address, refreshMs, onAddress, onOpen, onWorkers }: JobsProps) {
  const resource = useResource<JobsListAnswer>((signal) => api.list(signal), { now, ...(refreshMs ? { refreshMs } : {}) });
  const link = useMainLink(resource, "the main", now);
  const [search, setSearch] = useState({ from: address.q, text: address.q });
  if (search.from !== address.q) {
    setSearch({ from: address.q, text: address.q });
  }
  const data = resource.state.data;
  const [fresh, setFresh] = useState<{ of: JobsListAnswer | null; ids: string[] }>({ of: null, ids: [] });
  if (data && fresh.of !== data) {
    setFresh({ of: data, ids: changedJobs(fresh.of, data) });
  }
  return (
    <JobsView
      state={resource.state}
      link={link}
      address={address}
      search={search.text}
      fresh={fresh.ids}
      onSearch={(text) => {
        setSearch({ from: address.q, text });
        onAddress({ ...address, q: text }, { replace: true });
      }}
      onFilter={(next) => onAddress({ ...next, q: search.text })}
      onOpen={onOpen}
      onWorkers={onWorkers}
      onRetry={resource.retry}
    />
  );
}
