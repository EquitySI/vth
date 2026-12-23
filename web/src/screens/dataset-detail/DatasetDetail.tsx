import { useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import type { DatasetsCalls } from "../../api/datasets-types";
import { liveJobFor, type Job } from "../../api/jobs";
import { SqlError, type DatasetDetail as DatasetData, type DatasetExploreCalls, type DatasetJob, type DatasetRow } from "../../design/contract/datasets";
import { useDevice } from "../../design/primitives";
import { DeleteDialog } from "../datasets/DeleteDialog";
import { symbolListAddress } from "../datasets/entries";
import { StartDialog } from "../datasets/StartDialog";
import { toErrorView, useResource } from "../shared/resource";
import { chartSymbol, exploreAddress, FIRST_VIEW, parseExploreAddress, type ExploreAddress, type View } from "./address";
import { DatasetDetailView } from "./DatasetDetailView";
import { isDay } from "./FilterPane";
import { addFilter, draftError, draftFor, requestFilter } from "./filters";
import { editorText, exploreReducer, initialExploreModel, PAGE_ROWS, refreshNote, type DatasetPage } from "./model";
import { SQL_PAGE, STARTER_QUERY } from "./sql";
import { useAsked } from "./useAsked";

// The container of S-13: loads the dataset, asks for the page of rows the address wants (`data query`), runs the query in
// the address (`data sql`, PC), loads the statistics apart (they can take 30 s), and follows the download or the update
// of this dataset that runs in this window (its jobs).

export interface DatasetDetailProps {
  api: DatasetExploreCalls;
  /** The download, refresh, cancel and delete of the datasets list. */
  actions: Pick<DatasetsCalls, "download" | "refresh" | "cancel" | "remove">;
  /** The jobs of this window (`useJobs`): a running download or refresh of this dataset is laid over it. */
  jobs: readonly Job[];
  now: () => string;
  id: string;
  /** The address's query: the view and its inputs. */
  query: URLSearchParams;
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
}

const RUNNING = ["queued", "running"];

/** The running download or refresh of this dataset, as the job the page shows. */
export function jobOf(jobs: readonly Job[], id: string): (DatasetJob & { source: Job }) | null {
  const found = jobs.find((entry) => entry.kind === "download" && entry.meta.dataset_id === id && RUNNING.includes(entry.state));
  return found ? { id: found.id, percent: Math.round(found.view.percent), label: found.view.label, source: found } : null;
}

type Dialog = { kind: "delete" } | { kind: "start"; row: Pick<DatasetRow, "id" | "interval" | "listed" | "broker_name" | "type"> } | null;

export function DatasetDetail({ api, actions, jobs, now, id, query, navigate }: DatasetDetailProps) {
  const { platform, widthClass } = useDevice();
  const pc = platform === "pc";
  const phone = !pc && widthClass === "phone";
  const asked = parseExploreAddress(query);
  // SQL is on the PC only: elsewhere its address shows the table.
  const view: ExploreAddress = asked.view === "sql" && !pc ? { ...asked, view: "table", page: 1 } : asked;
  const [model, dispatch] = useReducer(exploreReducer, undefined, initialExploreModel);
  const load = async (signal: AbortSignal): Promise<DatasetPage> => {
    const list = await api.list(signal);
    const row = list.find((item) => item.id === id);
    if (row && row.file === null) {
      return { dataset: null, row };
    }
    return { dataset: await api.show(id, signal), job: null };
  };
  const detail = useResource(load, { now });
  const running = jobOf(jobs, id);
  const page: DatasetPage | null = detail.state.data
    ? detail.state.data.dataset
      ? { dataset: liveJobFor([...jobs], id) ? { ...detail.state.data.dataset, live: true } : detail.state.data.dataset, job: running }
      : { dataset: null, row: running ? { ...detail.state.data.row, state: "downloading", job: running, error: null } : detail.state.data.row }
    : null;
  const dataset = page?.dataset ?? null;
  const [runs, setRuns] = useState(0);
  const [dialog, setDialog] = useState<Dialog>(null);

  // What was running ends: the page reads the dataset again, and says what the update changed.
  const before = useRef<{ job: Job; dataset: DatasetData | null } | null>(null);
  const noteFor = useRef<DatasetData | null>(null);
  const ended = useEffectEvent((job: Job, held: DatasetData | null) => {
    if (job.state === "succeeded") {
      noteFor.current = held;
      detail.refresh();
    } else if (job.state === "cancelled") {
      detail.refresh();
      dispatch({ type: "announce", tone: "info", text: `The ${job.label.startsWith("refresh") ? "update" : "download"} of ${id} was cancelled. Nothing was written.` });
    } else {
      detail.refresh();
      dispatch({ type: "announce", tone: "danger", text: `The ${job.label.startsWith("refresh") ? "update" : "download"} of ${id} failed: ${job.error?.message ?? "the server gave no reason."}` });
    }
  });
  useEffect(() => {
    if (running) {
      before.current = { job: running.source, dataset };
      return;
    }
    const last = before.current;
    if (last) {
      before.current = null;
      const done = jobs.find((entry) => entry.id === last.job.id);
      ended(done ?? last.job, last.dataset);
    }
  }, [running?.id, running?.source.state]);
  // The page that was read again after an update: what changed is announced once.
  const fresh = detail.state.data?.dataset ?? null;
  useEffect(() => {
    const held = noteFor.current;
    if (held && fresh && !detail.state.stale) {
      noteFor.current = null;
      const note = refreshNote(held, fresh);
      dispatch({ type: "announce", text: note.text, tone: note.tone, changed: note.changed });
    }
  }, [fresh, detail.state.stale]);

  const tableRequest = {
    columns: view.columns,
    symbols: view.symbols,
    from: view.from,
    to: view.to,
    filters: view.filters.map(requestFilter),
    sort: view.sort,
    offset: (view.page - 1) * PAGE_ROWS,
    limit: PAGE_ROWS,
  };
  const rows = useAsked(dataset && view.view === "table" ? JSON.stringify([tableRequest, dataset.modified]) : null, (signal) => api.query(id, tableRequest, signal), {
    updating: true,
  });
  const sqlRequest = { sql: view.sql, offset: (view.page - 1) * SQL_PAGE, limit: SQL_PAGE };
  // The engine's reason travels beside the answer: `useAsked` keeps an error's code and words only.
  const sql = useAsked(dataset && view.view === "sql" && view.sql ? JSON.stringify([runs, sqlRequest]) : null, async (signal) => {
    try {
      return { result: await api.sql(id, sqlRequest, signal), error: null };
    } catch (error) {
      if (error instanceof SqlError) {
        return { result: null, error: { reason: error.reason, message: error.message } };
      }
      throw error;
    }
  });
  const limits = useAsked(dataset && view.view === "sql" ? "limits" : null, (signal) => api.sqlLimits(signal), { background: true });
  const symbol = chartSymbol(view, dataset?.symbols ?? []);
  const chartQuery = {
    symbol,
    from: view.from,
    to: view.to,
    max_points: phone ? 60 : pc ? 1000 : 120,
    interval: dataset?.interval ?? null,
    unit: dataset?.instruments.find((item) => item.name === symbol)?.unit ?? null,
  };
  const bars = useAsked(dataset && view.view === "chart" ? JSON.stringify([chartQuery, dataset.modified]) : null, (signal) => api.bars(id, chartQuery, signal), {
    updating: true,
  });
  const stats = useAsked(dataset ? `stats|${dataset.modified}` : null, (signal) => api.stats(id, signal), { background: true });
  const unsupported = sql.value?.error?.reason === "unsupported";

  const go = (change: Partial<ExploreAddress>, replace = false) => navigate(exploreAddress(id, { ...view, ...change }), replace ? { replace: true } : undefined);
  /** A change to what the table holds starts at its first page. */
  const narrow = (change: Partial<ExploreAddress>, replace = false) => go({ page: 1, ...change }, replace);
  const period = (from: string | null, to: string | null) => {
    dispatch({ type: "clear-period" });
    narrow({ from, to });
  };
  const show = (next: View) => {
    dispatch({ type: "leave", place: view });
    const held = model.places[next] ?? { ...FIRST_VIEW, view: next };
    // The views are one place: the symbols and the period of the bar go with the person, and the address is replaced, not added to.
    navigate(exploreAddress(id, { ...held, symbols: view.symbols, from: view.from, to: view.to, factsHidden: view.factsHidden }), { replace: true });
  };

  const failed = (text: string) => (error: unknown) => dispatch({ type: "announce", tone: "danger", text: `${text}: ${toErrorView(error).message}` });
  const refresh = () => actions.refresh(id, () => undefined).catch(failed("The update did not start"));
  const cancel = () => {
    const job = page ? (page.dataset ? page.job : page.row.job) : null;
    if (job) {
      actions.cancel(job.id);
    }
    return undefined;
  };
  const download = () => {
    if (page) {
      setDialog({ kind: "start", row: page.dataset ?? page.row });
    }
  };

  // A press that has been sent and not yet drawn: a second press before the page shows the run is the same press.
  const sent = useRef(false);
  useEffect(() => {
    sent.current = false;
  }, [view.sql, runs]);
  const onRun = () => {
    const text = editorText(model, view.sql, STARTER_QUERY).trim();
    if (!text || unsupported || sent.current) {
      return;
    }
    sent.current = true;
    // The same query again is a new run; a new one goes into the address, which runs it.
    if (text === view.sql) {
      setRuns((count) => count + 1);
    } else {
      go({ sql: text, page: 1 });
    }
  };

  return (
    <DatasetDetailView
      dialog={
        dialog?.kind === "delete" && dataset ? (
          <DeleteDialog
            dataset={dataset}
            onConfirm={() =>
              actions.remove(id).then(() => {
                detail.retry();
              })
            }
            onClose={() => setDialog(null)}
          />
        ) : dialog?.kind === "start" ? (
          <StartDialog
            dataset={dialog.row}
            now={now}
            onStart={(datasetId, start) => actions.download(datasetId, start, () => undefined)}
            onClose={() => setDialog(null)}
          />
        ) : null
      }
      id={id}
      state={{ ...detail.state, data: page }}
      view={view}
      asked={asked.view}
      model={model}
      rows={{ result: rows.value, busy: rows.busy, error: rows.error }}
      sql={{
        result: sql.value?.result ?? null,
        error: sql.value?.error ?? (sql.error ? { reason: null, message: sql.error.message } : null),
        running: sql.busy,
        cancelled: sql.stopped,
        slow: sql.slow,
      }}
      limits={limits.value}
      bars={{ data: bars.value, busy: bars.busy, slow: bars.slow, error: bars.error }}
      stats={{ data: stats.value, slow: stats.slow, failure: stats.error }}
      onList={() => navigate("/research/datasets")}
      onRetry={detail.retry}
      onDismiss={() => dispatch({ type: "dismiss" })}
      onView={show}
      onChartSymbol={(next) => go({ symbol: next }, true)}
      onChartPeriod={(from, to) => go({ from, to })}
      onRetryBars={bars.retry}
      onFacts={(factsHidden) => go({ factsHidden })}
      onColumns={(columns) => go({ columns })}
      onSymbols={(symbols) => narrow({ symbols }, true)}
      onPeriod={period}
      onPeriodText={(which, text) => {
        if (text === "" || isDay(text)) {
          dispatch({ type: "period", which, text: null });
          narrow({ [which]: text || null });
        } else {
          dispatch({ type: "period", which, text });
        }
      }}
      onDraft={(draft) => dispatch({ type: "draft", draft })}
      onAddFilter={() => {
        if (!dataset) {
          return;
        }
        const draft = model.draft ?? draftFor(dataset.columns, "close");
        if (draftError(dataset.columns, draft)) {
          dispatch({ type: "draft", draft: { ...draft, attempted: true } });
          return;
        }
        dispatch({ type: "draft", draft: { ...draft, value: "", attempted: false } });
        narrow({ filters: addFilter(view.filters, draft) });
      }}
      onRemoveFilter={(index) => narrow({ filters: view.filters.filter((_, at) => at !== index) })}
      onUnsort={() => narrow({ sort: null })}
      onClearFilters={() => {
        dispatch({ type: "clear-period" });
        narrow({ symbols: [], from: null, to: null, filters: [], sort: null });
      }}
      onSort={(column) => narrow({ sort: { column, desc: view.sort?.column === column ? !view.sort.desc : false } })}
      onPage={(next) => go({ page: next })}
      onRetryRows={rows.retry}
      onType={(text) => dispatch({ type: "typed", from: view.sql, text })}
      onRun={onRun}
      onCancelSql={sql.stop}
      onRefresh={refresh}
      onDownload={download}
      onSymbolList={(market) => navigate(symbolListAddress(market))}
      onDelete={() => setDialog({ kind: "delete" })}
      onCancel={cancel}
      onStatsSymbol={(next) => dispatch({ type: "stats-symbol", symbol: next })}
      onRetryStats={stats.retry}
    />
  );
}
