import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { errorText, run } from "../../api/cli";
import { datasetsListAll, startLive } from "../../api/datasets";
import { cancelJob, startJob, useJob, type Job } from "../../api/jobs";
import { useJobStream } from "../../api/sse";
import { universeMarkets } from "../../api/alphas";
import type { DatasetRow } from "../../design/contract/datasets";
import type { MarketSymbols } from "../../design/contract/universe";
import { datasetAddress, symbolListAddress } from "../datasets/entries";
import { useResource } from "../shared/resource";
import { listArgv, listFormReducer, listRows, firstDraft, pickedRow, scopeOf, startOf, fieldErrors, type DownloadPlan, type ListDraft } from "./listForm";
import { DownloadDataView, type ListJob } from "./DownloadDataView";
import { usePlacement, type PlacementWiring } from "../workers/placement/usePlacement";

// The container of S-14: reads the datasets (`data list --all`), keeps the form,
// asks `data download --check` for the plan, starts `data download --id ID` as a job of this window, follows and cancels
// it, and keeps the dataset live when asked. The dataset picked is the address's `dataset`. The lists (`data markets list`)
// are read beside it, for the words of the list's link: the form does not wait for them.

export interface DownloadApi {
  list: (signal?: AbortSignal) => Promise<DatasetRow[]>;
  markets: () => Promise<MarketSymbols[]>;
  check: (argv: string[]) => Promise<DownloadPlan>;
  /** Starts the download as a job of this window; returns its id. */
  start: (argv: string[], id: string, onDone: (job: Job) => void) => string;
  cancel: (jobId: string) => void;
  live: (id: string) => void;
}

export const downloadApi: DownloadApi = {
  list: () => datasetsListAll(),
  markets: universeMarkets,
  check: (argv) => run<DownloadPlan>(argv),
  start: (argv, id, onDone) => startJob("download", `download ${id}`, argv, { meta: { dataset_id: id }, onDone }),
  cancel: cancelJob,
  live: (id) => {
    startLive(id);
  },
};

export interface DownloadDataProps {
  api?: DownloadApi | undefined;
  now: () => string;
  /** The address's `dataset`; "" picks the first dataset the form can download. */
  dataset: string;
  /** Write the dataset picked to the address. */
  onDataset: (id: string) => void;
  navigate: (address: string) => void;
  placement?: PlacementWiring | undefined;
}

type Asked = { argv: string[]; dataset: string; scope: "missing" | "all"; start: string; end: string; live: boolean };

export function DownloadData({ api = downloadApi, now, dataset, onDataset, navigate, placement }: DownloadDataProps) {
  const resource = useResource<DatasetRow[]>(async (signal) => listRows(await api.list(signal)), { now });
  const rows = useMemo(() => resource.state.data ?? [], [resource.state.data]);
  const [form, dispatch] = useReducer(listFormReducer, dataset, (id: string) => ({ draft: firstDraft(id), check: { status: "idle" as const } }));
  const row = pickedRow(rows, form.draft.dataset);
  const [asked, setAsked] = useState<Asked | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const view = useJobStream(jobId);
  const started = useJob(jobId)?.started ?? null;
  const [lists, setLists] = useState<MarketSymbols[]>([]);
  useEffect(() => {
    let open = true;
    // Without them the link says only "Open the symbol list".
    api.markets().then((read) => open && setLists(read), () => undefined);
    return () => {
      open = false;
    };
  }, [api]);

  // The address names the dataset: a link or Back picks another; the first read picks one when it named none or an unknown one.
  useEffect(() => {
    if (dataset !== form.draft.dataset && rows.some((item) => item.id === dataset)) {
      dispatch({ type: "edit", change: { dataset, scope: null } });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataset, rows]);
  useEffect(() => {
    if (row && row.id !== form.draft.dataset) {
      dispatch({ type: "edit", change: { dataset: row.id } });
    }
    if (row && row.id !== dataset) {
      onDataset(row.id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row?.id]);

  const ask = useMemo(() => ({ kind: "data_download" as const, datasets: [], source: row?.source ?? row?.broker ?? "" }), [row?.source, row?.broker]);
  const place = usePlacement(placement, ask);
  const placed = place?.placed;
  const notice = view.log.find((line) => line.startsWith("placement: "));
  const dispatched = (view.result as { dispatch?: unknown } | null)?.dispatch;
  useEffect(() => {
    placed?.(dispatched ?? notice);
  }, [placed, dispatched, notice]);

  const checks = useRef(0);
  const check = () => {
    if (!row || Object.keys(fieldErrors({ ...form, check: { status: "idle" } }, now())).length > 0) {
      return undefined;
    }
    const mine = ++checks.current;
    dispatch({ type: "checking" });
    return api.check(listArgv(form.draft, row, now(), { check: true })).then(
      (plan) => mine === checks.current && dispatch({ type: "checked", plan }),
      (error: unknown) => mine === checks.current && dispatch({ type: "failed", message: errorText(error) }),
    );
  };

  const begin = (what: Asked) => {
    setAsked(what);
    setCancelling(false);
    setJobId(
      api.start(what.argv, what.dataset, (job) => {
        if (job.state === "succeeded" && what.live) {
          api.live(what.dataset);
        }
      }),
    );
  };

  const start = () => {
    if (asked && jobId) {
      // Try again and Start again send what was asked before.
      begin(asked);
      return;
    }
    if (!row || (place?.view.blocked ?? null) !== null || form.check.status !== "ok") {
      return;
    }
    const draft: ListDraft = form.draft;
    begin({
      argv: listArgv(draft, row, now(), { on: place?.args ?? [] }),
      dataset: row.id,
      scope: scopeOf(draft, row),
      start: startOf(draft, row, now()),
      end: draft.end.trim(),
      live: draft.live,
    });
  };

  const job: ListJob | null =
    asked && jobId
      ? {
          id: jobId,
          dataset: asked.dataset,
          state: view.state === "idle" ? "queued" : view.state,
          percent: view.percent,
          info: view.info,
          result: view.result as ListJob["result"],
          error: view.error?.message ?? null,
          started,
          cancelling,
          asked: { scope: asked.scope, start: asked.start, end: asked.end, live: asked.live },
        }
      : null;

  return (
    <DownloadDataView
      state={resource.state}
      model={row ? { ...form, draft: { ...form.draft, dataset: row.id } } : form}
      job={job}
      now={now()}
      list={lists.find((market) => market.id === row?.market_id) ?? null}
      onBack={() => navigate("/research/datasets")}
      placement={place}
      onRetry={resource.retry}
      onEdit={(change) => {
        dispatch({ type: "edit", change });
        if (change.dataset !== undefined && change.dataset !== dataset) {
          onDataset(change.dataset);
        }
      }}
      onList={(market) => navigate(symbolListAddress(market))}
      onCheck={check}
      onStart={start}
      onCancel={() => {
        if (jobId) {
          setCancelling(true);
          api.cancel(jobId);
        }
      }}
      onOpenDataset={(id) => navigate(datasetAddress(id))}
      onChange={() => {
        if (job && (job.state === "queued" || job.state === "running")) {
          return;
        }
        setAsked(null);
        setJobId(null);
        dispatch({ type: "edit", change: {} });
        // What is missing may have changed with the job.
        resource.refresh();
      }}
    />
  );
}
