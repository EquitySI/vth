import { useQuery } from "@tanstack/react-query";
import { Radio } from "lucide-react";
import { errorText } from "../api/client";
import { datasetQuotes, startLive } from "../api/commands";
import { cancelJob, liveJobFor, useJobs } from "../api/jobs";
import { useI18n } from "../lib/i18n";
import { DataTable } from "./DataTable";

const RUNNING = ["queued", "running"];

/** Ids of the datasets whose realtime feed is running (a live feed is a job of kind "live"). */
export function useLiveIds(): Set<string> {
  const jobs = useJobs();
  return new Set(jobs.filter((j) => j.kind === "live" && RUNNING.includes(j.state)).map((j) => String(j.meta.dataset_id)));
}

/** Starts or stops the realtime feed of a dataset. */
export function LiveButton({ id, onError }: { id: string; onError?: (message: string) => void }) {
  const { t } = useI18n();
  const jobs = useJobs();
  const on = useLiveIds().has(id);
  const toggle = () => {
    try {
      const running = liveJobFor(jobs, id);
      if (running) cancelJob(running.id);
      else startLive(id);
    } catch (e) {
      onError?.(errorText(e));
    }
  };
  return (
    <button className={`btn ${on ? "border-good text-good" : ""}`} title={t(on ? "live.stopTitle" : "live.startTitle")} onClick={toggle}>
      <Radio size={14} className={on ? "animate-pulse" : ""} /> {t(on ? "live.on" : "live.goLive")}
    </button>
  );
}

/** Latest prices of the dataset's symbols from the vendor, refreshed every few seconds. */
export function LiveTab({ id }: { id: string }) {
  const { t } = useI18n();
  const live = useLiveIds().has(id);
  const quotes = useQuery({
    queryKey: ["quotes", id],
    retry: false,
    refetchInterval: 10_000,
    queryFn: async () => (await datasetQuotes(id)).items,
  });
  return (
    <div className="space-y-3">
      <div className="text-sm text-muted">
        {t(live ? "live.runningAbout" : "live.stoppedAbout")}
      </div>
      {quotes.isError && <pre className="whitespace-pre-wrap text-sm text-bad">{errorText(quotes.error)}</pre>}
      {quotes.isLoading && <div className="text-sm text-muted">{t("live.loading")}</div>}
      {quotes.data && (
        <DataTable
          columns={[t("live.colSymbol"), t("live.colPrice"), t("live.colChange"), t("live.colVolume"), t("live.colSession"), t("live.colAt")]}
          rows={quotes.data.map((q) => [q.symbol, q.price, q.change_pct, q.volume, q.session, q.at?.slice(11, 19) ?? ""])}
          max="32rem"
        />
      )}
    </div>
  );
}
