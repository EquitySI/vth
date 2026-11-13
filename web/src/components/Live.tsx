import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Radio } from "lucide-react";
import { api, errorText, unwrap } from "../api/client";
import { useJobs } from "../api/hooks";
import { DataTable } from "./DataTable";

const RUNNING = ["queued", "running"];

/** Ids of the datasets whose realtime feed is running (a live feed is a job of kind "live"). */
export function useLiveIds(): Set<string> {
  const jobs = useJobs();
  return new Set((jobs.data ?? []).filter((j) => j.kind === "live" && RUNNING.includes(j.state)).map((j) => j.label.replace(/^live /, "")));
}

/** Starts or stops the realtime feed of a dataset. */
export function LiveButton({ id, onError }: { id: string; onError?: (message: string) => void }) {
  const qc = useQueryClient();
  const on = useLiveIds().has(id);
  const toggle = async () => {
    try {
      if (on) await api.DELETE("/api/v1/datasets/{dataset_id}/live", { params: { path: { dataset_id: id } } });
      else await unwrap(api.POST("/api/v1/datasets/{dataset_id}/live", { params: { path: { dataset_id: id } } }));
    } catch (e) {
      onError?.(errorText(e));
    }
    await qc.invalidateQueries({ queryKey: ["jobs"] });
  };
  return (
    <button className={`btn ${on ? "border-good text-good" : ""}`} title={on ? "Stop the realtime feed" : "Keep this dataset current with a realtime feed"} onClick={() => void toggle()}>
      <Radio size={14} className={on ? "animate-pulse" : ""} /> {on ? "Live" : "Go live"}
    </button>
  );
}

/** Latest prices of the dataset's symbols from the vendor, refreshed every few seconds. */
export function LiveTab({ id }: { id: string }) {
  const live = useLiveIds().has(id);
  const quotes = useQuery({
    queryKey: ["quotes", id],
    retry: false,
    refetchInterval: 10_000,
    queryFn: () => unwrap(api.GET("/api/v1/datasets/{dataset_id}/quotes", { params: { path: { dataset_id: id } } })),
  });
  return (
    <div className="space-y-3">
      <div className="text-sm text-muted">
        {live
          ? "The realtime feed is running: each bar that closes is added to this dataset, and the prices below follow the market."
          : "The realtime feed is stopped. Press Go live to add each new closed bar to this dataset as it happens."}
      </div>
      {quotes.isError && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(quotes.error)}</pre>}
      {quotes.isLoading && <div className="text-sm text-muted">Loading prices…</div>}
      {quotes.data && (
        <DataTable
          columns={["symbol", "price", "change %", "volume", "session", "at"]}
          rows={quotes.data.map((q) => [q.symbol, q.price, q.change_pct, q.volume, q.session, q.at?.slice(11, 19) ?? ""])}
          max="32rem"
        />
      )}
    </div>
  );
}
