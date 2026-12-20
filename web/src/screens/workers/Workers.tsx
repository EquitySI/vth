import { useTicker } from "../devices/useTicker";
import { NowProvider } from "../shared/clock";
import { useReducer, useState } from "react";
import type { WorkerState, WorkersApi, WorkersList } from "../../design/contract/workers";
import { toErrorView, useResource } from "../shared/resource";
import { askReducer } from "./ask";
import { useMainLink } from "./mainLink";
import { WorkersView } from "./WorkersView";
import type { WorkersAddress } from "./workers";

// The Workers list as a container: reads `nodes list` (every 2 s while heartbeats tick), keeps the open question and
// runs Rename and Revoke. What the person filtered is the address the route gives; every change goes back through it.

export interface WorkersProps {
  api: WorkersApi;
  now: () => string;
  address: WorkersAddress;
  /** Read the list again every this many ms (the realtime scenario); left out, once. */
  refreshMs?: number | undefined;
  onAddress: (address: WorkersAddress, options?: { replace?: boolean }) => void;
  onOpen: (id: string) => void;
  onAdd: () => void;
  /** All jobs of the main (UX-10 W2). */
  onJobs?: (() => void) | undefined;
}

/** The ids whose state, reason or load changed between two reads. */
export function changedRows(before: WorkersList | null, after: WorkersList): string[] {
  if (!before) {
    return [];
  }
  return after.workers
    .filter((one) => {
      const was = before.workers.find((other) => other.id === one.id);
      return !was || was.state !== one.state || was.load?.running !== one.load?.running;
    })
    .map((one) => one.id);
}

export function Workers({ api, now, address, refreshMs, onAddress, onOpen, onAdd, onJobs }: WorkersProps) {
  const clock = useTicker(now);
  const resource = useResource<WorkersList>((signal) => api.list(signal), { now, ...(refreshMs ? { refreshMs } : {}) });
  const [ask, dispatch] = useReducer(askReducer, null);
  const link = useMainLink(resource, resource.state.data?.main.name ?? "the main", now);
  const [search, setSearch] = useState({ from: address.q, text: address.q });
  if (search.from !== address.q) {
    setSearch({ from: address.q, text: address.q });
  }
  // Rows that changed at the last read are tinted until the next one.
  const data = resource.state.data;
  const [fresh, setFresh] = useState<{ of: WorkersList | null; ids: string[] }>({ of: null, ids: [] });
  if (data && fresh.of !== data) {
    setFresh({ of: data, ids: changedRows(fresh.of, data) });
  }

  const confirm = () => {
    if (!ask) {
      return undefined;
    }
    const call = ask.kind === "rename" ? api.rename(ask.id, ask.name.trim()) : api.revoke(ask.id);
    return call.then(
      () => {
        dispatch({ type: "close" });
        resource.retry();
      },
      (error: unknown) => dispatch({ type: "refused", problem: toErrorView(error).message }),
    );
  };
  const worker = (id: string) => data?.workers.find((one) => one.id === id);

  return (
    <NowProvider now={clock}>
    <WorkersView
      state={resource.state}
      link={link}
      address={address}
      search={search.text}
      ask={ask}
      fresh={fresh.ids}
      onSearch={(text) => {
        setSearch({ from: address.q, text });
        onAddress({ ...address, q: text }, { replace: true });
      }}
      onStates={(states: WorkerState[]) => onAddress({ ...address, q: search.text, states })}
      onOpen={onOpen}
      onAdd={onAdd}
      onJobs={onJobs}
      onRename={(id) => {
        const one = worker(id);
        if (one) {
          dispatch({ type: "rename", worker: one });
        }
      }}
      onRevoke={(id) => {
        const one = worker(id);
        if (one) {
          dispatch({ type: "revoke", worker: one });
        }
      }}
      onAskName={(text) => dispatch({ type: "name", text })}
      onAskTyped={(text) => dispatch({ type: "typed", text })}
      onAskConfirm={confirm}
      onAskClose={() => dispatch({ type: "close" })}
      onRetry={resource.retry}
    />
    </NowProvider>
  );
}
