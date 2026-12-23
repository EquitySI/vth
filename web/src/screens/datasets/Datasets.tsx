import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { DatasetRow } from "../../design/contract/datasets";
import type { DatasetsCalls } from "../../api/datasets-types";
import type { Job } from "../../api/jobs";
import { PluginInstalls, type PluginInstallApi } from "../shared/PluginInstalls";
import { toErrorView, useResource } from "../shared/resource";
import { DatasetsView } from "./DatasetsView";
import { DeleteDialog } from "./DeleteDialog";
import { DOWNLOAD_ADDRESS, datasetAddress, downloadAddress, pluginAddress, symbolListAddress, type RowAction } from "./entries";
import { readFollows, setFollow, withFollows, type Followed } from "./follow";
import { arrived, withJob, type ListView } from "./list";
import { initialListModel, isEmptyData, listReducer, type DatasetsData } from "./model";
import { Storage, type StorageApi } from "./storage/Storage";

// The container of S-12: reads `data list --all`, lays the downloads that run in this window over the rows, and runs the
// row actions and the Delete dialog. The list and the follow list are read again on a timer, so a download another window, a
// terminal or the phone started shows too, and is marked New when it ends. The view draws it all.

export interface DatasetsProps {
  api: DatasetsCalls;
  /** The jobs of this window (`useJobs`): a running download is laid over its row. */
  jobs: readonly Job[];
  now: () => string;
  view: ListView;
  /** Write the view to the address. */
  onView: (change: Partial<ListView>, options?: { replace?: boolean }) => void;
  /** Go to an address of the app. */
  navigate: (address: string) => void;
  /** The data cache of the Storage panel (`data cache status|set|clear`, `config show`). */
  storage?: StorageApi | undefined;
  /** The dataset plugins of the catalog, installed in place under the list (UX11-19). */
  installs?: PluginInstallApi | undefined;
}

const RUNNING = ["queued", "running"];
const FOLLOWS_AGAIN_MS = 15_000;
/** How often the list is read again: sooner while a dataset is on its way. */
export const LIST_AGAIN_MS = 15_000;
export const LIST_RUNNING_MS = 5_000;

/** The running download or refresh of a dataset, as the row's job, and the live feed this window keeps for it. */
function jobsOver(items: DatasetRow[], jobs: readonly Job[]): DatasetRow[] {
  const running = (kind: string, id: string) => jobs.find((entry) => entry.kind === kind && entry.meta.dataset_id === id && RUNNING.includes(entry.state));
  return items.map((row) => {
    const job = running("download", row.id);
    const live = row.live || running("live", row.id) !== undefined;
    const kept = live === row.live ? row : { ...row, live };
    return job ? withJob(kept, { id: job.id, percent: Math.round(job.view.percent), label: job.view.label }) : kept;
  });
}

export function Datasets({ api, jobs, now, view, onView, navigate, storage, installs }: DatasetsProps) {
  const [going, setGoing] = useState(false);
  const resource = useResource<DatasetsData>(async (signal) => ({ items: await api.list(signal) }), { now, isEmpty: isEmptyData, refreshMs: going ? LIST_RUNNING_MS : LIST_AGAIN_MS });
  const follows = useResource(readFollows, { now, refreshMs: FOLLOWS_AGAIN_MS });
  const [model, dispatch] = useReducer(listReducer, undefined, initialListModel);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [busy, setBusy] = useState<string[]>([]);
  const { refresh } = resource;

  // Two reads compared: what was on its way, or not there, and now has its data is New.
  const items = resource.state.data?.items ?? null;
  const last = useRef<DatasetRow[] | null>(null);
  const compare = useEffectEvent((now: DatasetRow[]) => {
    arrived(last.current, now).forEach((id) => dispatch({ type: "fresh", id }));
    last.current = now;
    setGoing(now.some((row) => row.state === "downloading"));
  });
  useEffect(() => {
    if (items) {
      compare(items);
    }
  }, [items]);

  const say = (tone: "success" | "info" | "danger", text: string) => dispatch({ type: "announce", announcement: { tone, text } });
  const failed = (text: string) => (error: unknown) => say("danger", `${text}: ${toErrorView(error).message}`);

  /** What a download or a refresh did, once its job has ended: the list is read again. */
  const ended = (id: string, what: string) => (job: Job) => {
    refresh();
    if (job.state === "succeeded") {
      const symbols = Array.isArray(job.result?.symbols) ? job.result.symbols.length : null;
      say("success", symbols === null ? `${id} is ${what === "refresh" ? "up to date" : "downloaded"}.` : `${id} is ${what === "refresh" ? "up to date" : "downloaded"}: ${symbols} symbols.`);
      dispatch({ type: "fresh", id });
    } else if (job.state === "cancelled") {
      say("info", `The ${what} of ${id} was cancelled. Nothing was written.`);
    } else {
      say("danger", `The ${what} of ${id} failed: ${job.error?.message ?? "the server gave no reason."}`);
    }
  };

  const working = (key: string, run: () => Promise<unknown>) => {
    setBusy((keys) => [...keys, key]);
    return run().finally(() => setBusy((keys) => keys.filter((entry) => entry !== key)));
  };

  const follow = async (id: string, on: boolean) => {
    const list = await setFollow(id, on);
    follows.patch(() => list);
    say("success", on ? `${id} is followed: vth serve adds its new bars until you turn Follow off.` : `${id} is no longer followed. Its data stays.`);
  };

  const onRow = (action: RowAction, row: DatasetRow & Followed) => {
    switch (action) {
      case "open":
        navigate(datasetAddress(row.id));
        return undefined;
      case "download":
      case "missing":
        navigate(downloadAddress(row.id));
        return undefined;
      case "plugin": {
        const plugin = (row as DatasetRow & { plugin?: string | null }).plugin;
        if (plugin) {
          navigate(pluginAddress(plugin));
        }
        return undefined;
      }
      case "delete":
        setDeleting(row.id);
        return undefined;
      case "symbols":
        if (row.market_id) {
          navigate(symbolListAddress(row.market_id));
        }
        return undefined;
      case "cancel":
        if (row.job) {
          api.cancel(row.job.id);
        }
        return undefined;
      case "refresh":
        return working(`refresh ${row.id}`, () => api.refresh(row.id, ended(row.id, "refresh"))).catch(failed(`${row.id} was not refreshed`));
      case "follow":
        return working(`follow ${row.id}`, () => follow(row.id, row.follow === undefined)).catch(failed(`Follow of ${row.id} was not changed`));
      case "export":
        return working(`export ${row.id}`, () => api.save(row.id)).catch(failed(`${row.id} was not exported`));
    }
  };

  const rows = resource.state.data ? { ...resource.state, data: { items: withFollows(jobsOver(resource.state.data.items, jobs), follows.state.data) } } : resource.state;
  const open = rows.data?.items.find((row) => row.id === deleting) ?? null;

  return (
    <DatasetsView
      state={rows}
      follows={follows.state.data !== null}
      model={model}
      view={view}
      busy={busy}
      onView={onView}
      onRow={onRow}
      onOpen={(row) => navigate(datasetAddress(row.id))}
      onList={(market) => navigate(symbolListAddress(market))}
      onDownloadNew={() => navigate(DOWNLOAD_ADDRESS)}
      onRetry={resource.retry}
      onDismiss={() => dispatch({ type: "dismiss" })}
      storage={storage ? <Storage api={storage} now={now} onClose={() => onView({ panel: "" })} /> : undefined}
      plugins={
        installs ? (
          <PluginInstalls
            api={installs}
            kind="dataset"
            now={now}
            title="Dataset plugins"
            subtitle="A dataset plugin adds a dataset to the list above; download its data from there."
            doneNote={(item) => `${item.adds ?? item.title} is listed with the datasets.`}
            onInstalled={(item) => {
              refresh();
              if (item.adds) {
                dispatch({ type: "fresh", id: item.adds });
              }
            }}
          />
        ) : undefined
      }
    >
      {open ? (
        <DeleteDialog
          dataset={open}
          onConfirm={() =>
            api.remove(open.id).then(() => {
              refresh();
              say("success", `The data of ${open.id} was deleted.`);
            })
          }
          onClose={() => setDeleting(null)}
        />
      ) : null}
    </DatasetsView>
  );
}
