import { useQuery } from "@tanstack/react-query";
import { Download as DownloadIcon, Flag, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { errorText } from "../api/client";
import { sourceGroups, sourceSymbols, startDownload, startLive } from "../api/commands";
import { useSources } from "../api/hooks";
import { cancelJob } from "../api/jobs";
import { useJobStream } from "../api/sse";
import { JobProgress } from "../components/JobProgress";
import { Page } from "../components/Layout";
import { useI18n } from "../lib/i18n";

const YEAR = 365 * 86400_000;
const day = (ms: number) => new Date(ms).toISOString().slice(0, 10);

export function Download() {
  const { t } = useI18n();
  const sources = useSources();
  const [sourceId, setSourceId] = useState("vietnam");
  const [marketId, setMarketId] = useState("hose");
  const [interval, setInterval_] = useState("1d");
  const [start, setStart] = useState(day(Date.now() - 3 * YEAR));
  const [end, setEnd] = useState("");
  const [name, setName] = useState("");
  const [mode, setMode] = useState("replace");
  const [scale, setScale] = useState("");
  const [live, setLive] = useState(true);
  const [picked, setPicked] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState("");
  const [manual, setManual] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState("");

  const source = sources.data?.find((s) => s.id === sourceId);
  const market = source?.markets.find((m) => m.id === marketId);
  const vn = (sources.data ?? []).filter((s) => s.markets.some((m) => m.domestic));

  // keep the market and interval valid when the source changes
  useEffect(() => {
    if (source && !source.markets.some((m) => m.id === marketId)) setMarketId(source.markets[0]!.id);
  }, [source, marketId]);
  useEffect(() => {
    if (market && !market.intervals.includes(interval)) setInterval_(market.intervals.includes("1d") ? "1d" : market.intervals[0]!);
    setScale(market?.default_scale ? String(market.default_scale) : "");
    setPicked([]);
    setGroup("");
    setName(`${sourceId}_${marketId}_${interval}`.replace(/[^A-Za-z0-9_.-]/g, "_"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceId, marketId]);
  useEffect(() => {
    setName(`${sourceId}_${marketId}_${interval}`.replace(/[^A-Za-z0-9_.-]/g, "_"));
  }, [sourceId, marketId, interval]);

  const groups = useQuery({
    queryKey: ["groups", sourceId, marketId],
    enabled: !!market,
    queryFn: () => sourceGroups(sourceId, marketId),
  });
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(query), 300);
    return () => clearTimeout(t);
  }, [query]);
  const symbols = useQuery({
    queryKey: ["symbols", sourceId, marketId, group, debounced],
    enabled: !!market && (sourceId !== "yahoo" || debounced.length > 0),
    queryFn: () => sourceSymbols(sourceId, marketId, group || undefined, debounced || undefined, 400),
  });

  const job = useJobStream(jobId);
  const running = job.state === "queued" || job.state === "running";
  const result = job.result as { dataset_id?: string; rows?: number; symbols?: string[]; start?: string; end?: string; skipped?: string[]; size_bytes?: number; live?: boolean; live_job_id?: string } | null;

  const toggle = (s: string) => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : [...p, s]));
  const addManual = () => {
    const items = manual.split(/[\s,;]+/).map((s) => s.trim().toUpperCase()).filter(Boolean);
    setPicked((p) => [...new Set([...p, ...items])]);
    setManual("");
  };
  const shown = symbols.data ?? [];
  const allShown = shown.length > 0 && shown.every((s) => picked.includes(s.symbol));
  const profile = market?.profile;
  const clamp = useMemo(() => interval !== "1d" && sourceId === "vietnam", [interval, sourceId]);

  const submit = async () => {
    setError("");
    try {
      setJobId(
        startDownload(
          { source: sourceId, market: marketId, symbols: picked, interval, start: start || null, end: end || null, dataset_id: name, mode, scale: scale ? Number(scale) : null, live },
          `download ${name}`,
          (job) => {
            if (job.state === "succeeded" && live) startLive(name); // keep the dataset current
          },
        ),
      );
    } catch (e) {
      setError(errorText(e));
    }
  };
  const stop = () => jobId && cancelJob(jobId);

  return (
    <Page title={t("shared.downloadData")} actions={<Link className="btn" to="/datasets">{t("nav.datasets")}</Link>}>
      <div className="grid gap-4 xl:grid-cols-[1fr_24rem]">
        <div className="space-y-4">
          <div className="card p-4">
            <div className="mb-2 text-xs font-medium uppercase text-muted">{t("download.step1")}</div>
            <div className="mb-3 flex flex-wrap gap-2">
              {(sources.data ?? []).map((s) => (
                <button key={s.id} className={`btn ${s.id === sourceId ? "border-accent text-accent" : ""}`} onClick={() => setSourceId(s.id)}>
                  {s.markets.some((m) => m.domestic) && <Flag size={13} className="text-warn" />} {s.name}
                </button>
              ))}
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {(source?.markets ?? []).map((m) => (
                <button key={m.id} className={`rounded-md border p-2 text-left text-sm ${m.id === marketId ? "border-accent bg-panel2" : "border-line hover:border-accent"}`} onClick={() => setMarketId(m.id)}>
                  <div className="flex items-center justify-between">
                    <span className="font-medium">{m.name}</span>
                    <span className="flex gap-1 text-[10px]">
                      {m.domestic && <span className="rounded bg-warn/20 px-1 text-warn">{t("download.vietnam")}</span>}
                      {!m.tradable && <span className="rounded bg-bad/20 px-1 text-bad">{t("download.dataOnly")}</span>}
                    </span>
                  </div>
                  <div className="text-xs text-muted">{m.description}</div>
                </button>
              ))}
            </div>
            {source && source.notes.length > 0 && (
              <ul className="mt-3 list-disc space-y-0.5 pl-5 text-xs text-muted">{source.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            )}
            {vn.length > 0 && sourceId !== "vietnam" && <div className="mt-2 text-xs text-muted">{t("download.vnBefore")} <button className="text-accent" onClick={() => setSourceId("vietnam")}>{t("download.vnMarket")}</button>.</div>}
          </div>

          <div className="card p-4">
            <div className="mb-2 flex items-center justify-between">
              <div className="text-xs font-medium uppercase text-muted">{t("download.step2", { n: picked.length })}</div>
              {picked.length > 0 && <button className="text-xs text-muted hover:text-bad" onClick={() => setPicked([])}>{t("shared.clear")}</button>}
            </div>
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search size={14} className="absolute left-2 top-2.5 text-muted" />
                <input className="input w-60 pl-7" placeholder={sourceId === "yahoo" ? t("download.searchTicker") : t("download.searchSymbolName")} value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
              {(groups.data ?? []).length > 0 && (
                <select className="input w-64" value={group} onChange={(e) => setGroup(e.target.value)}>
                  <option value="">{t("download.allOf", { name: market?.name ?? "" })}</option>
                  {(groups.data ?? []).map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                </select>
              )}
              <button className="btn" disabled={!shown.length} onClick={() => setPicked(allShown ? picked.filter((p) => !shown.some((s) => s.symbol === p)) : [...new Set([...picked, ...shown.map((s) => s.symbol)])])}>
                {allShown ? t("download.unselectShown") : t("download.selectAllShown", { n: shown.length })}
              </button>
            </div>
            <div className="max-h-64 overflow-auto rounded-md border border-line">
              {symbols.isLoading && <div className="p-3 text-sm text-muted">{t("download.loadingSymbols")}</div>}
              {!symbols.isLoading && shown.length === 0 && <div className="p-3 text-sm text-muted">{sourceId === "yahoo" ? t("download.searchOrType") : t("download.noSymbols")}</div>}
              <div className="grid gap-px sm:grid-cols-2 lg:grid-cols-3">
                {shown.map((s) => (
                  <label key={s.symbol} className="flex cursor-pointer items-center gap-2 px-2 py-1 text-sm hover:bg-panel2">
                    <input type="checkbox" checked={picked.includes(s.symbol)} onChange={() => toggle(s.symbol)} />
                    <span className="font-medium">{s.symbol}</span>
                    <span className="truncate text-xs text-muted" title={s.name}>{s.name}</span>
                    {!s.tradable && <span className="ml-auto text-[10px] text-bad">{t("download.dataOnly")}</span>}
                  </label>
                ))}
              </div>
            </div>
            <div className="mt-2 flex gap-2">
              <input className="input" placeholder={t("download.typeTickers")} value={manual} onChange={(e) => setManual(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addManual()} />
              <button className="btn" onClick={addManual} disabled={!manual.trim()}>{t("shared.add")}</button>
            </div>
            {picked.length > 0 && (
              <div className="mt-2 flex max-h-24 flex-wrap gap-1 overflow-auto">
                {picked.map((p) => (
                  <span key={p} className="flex items-center gap-1 rounded bg-panel2 px-1.5 py-0.5 text-xs">{p}<button onClick={() => toggle(p)} aria-label={t("download.removeAria", { name: p })}><X size={11} /></button></span>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="space-y-4">
          <div className="card space-y-3 p-4">
            <div className="text-xs font-medium uppercase text-muted">{t("download.step3")}</div>
            <label className="block text-sm"><span className="mb-0.5 block text-xs text-muted">{t("shared.interval")}</span>
              <select className="input" value={interval} onChange={(e) => setInterval_(e.target.value)}>{(market?.intervals ?? []).map((i) => <option key={i}>{i}</option>)}</select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-sm"><span className="mb-0.5 block text-xs text-muted">{t("shared.from")}</span><input className="input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
              <label className="block text-sm"><span className="mb-0.5 block text-xs text-muted">{t("download.toNow")}</span><input className="input" type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
            </div>
            {clamp && <div className="text-xs text-warn">{t("download.clamp")}</div>}
            <label className="block text-sm"><span className="mb-0.5 block text-xs text-muted">{t("download.datasetName")}</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
            <label className="block text-sm"><span className="mb-0.5 block text-xs text-muted">{t("download.ifExists")}</span>
              <select className="input" value={mode} onChange={(e) => setMode(e.target.value)}>
                <option value="replace">{t("download.replace")}</option>
                <option value="merge">{t("download.merge")}</option>
              </select>
            </label>
            {market?.default_scale && (
              <label className="block text-sm"><span className="mb-0.5 block text-xs text-muted">{t("download.priceScale")}</span><input className="input" value={scale} onChange={(e) => setScale(e.target.value)} /></label>
            )}
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={live} onChange={(e) => setLive(e.target.checked)} />
              <span>{t("download.keepLive")}<span className="block text-xs text-muted">{t("download.keepLiveAbout")}</span></span>
            </label>
            {profile && <div className="rounded-md bg-panel2 px-3 py-2 text-xs text-muted">{t("download.profileNote")} <b className="text-fg">{profile}</b>.</div>}
            <button className="btn btn-primary w-full justify-center" disabled={!picked.length || !name || running} onClick={() => void submit()}>
              <DownloadIcon size={14} /> {picked.length ? t(picked.length > 1 ? "download.btnOther" : "download.btnOne", { n: picked.length }) : t("download.btn")}
            </button>
            {error && <pre className="whitespace-pre-wrap text-sm text-bad">{error}</pre>}
          </div>

          {job.state !== "idle" && (
            <div className="card space-y-3 p-4" aria-label={t("download.progressAria")}>
              <div className="flex items-baseline justify-between">
                <span className="text-sm font-medium">{running ? t("download.downloading") : job.state === "succeeded" ? t("download.complete") : job.state === "cancelled" ? t("runs.stateCancelled") : t("runs.stateFailed")}</span>
                <span className="text-2xl font-semibold tabular-nums">{job.percent.toFixed(0)}%</span>
              </div>
              <JobProgress view={job} onCancel={stop} />
              {running && (
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="rounded bg-panel2 p-1.5"><div className="text-muted">{t("download.requests")}</div><div className="text-sm">{String(job.info.chunks_done ?? 0)} / {String(job.info.chunks_total ?? "–")}</div></div>
                  <div className="rounded bg-panel2 p-1.5"><div className="text-muted">{t("shared.rows")}</div><div className="text-sm">{Number(job.info.rows ?? 0).toLocaleString()}</div></div>
                  <div className="rounded bg-panel2 p-1.5"><div className="text-muted">{t("download.now")}</div><div className="truncate text-sm">{String(job.info.symbol ?? "")}</div></div>
                </div>
              )}
              {job.log.length > 0 && <div className="max-h-24 overflow-auto font-mono text-[11px] text-muted">{job.log.slice(-8).map((l, i) => <div key={i}>{l}</div>)}</div>}
              {job.state === "failed" && <pre className="whitespace-pre-wrap text-sm text-bad">{job.error?.message}</pre>}
              {job.state === "succeeded" && result && (
                <div className="space-y-2 text-sm">
                  <div>{t("download.resultLine", { rows: result.rows?.toLocaleString() ?? "", symbols: result.symbols?.length ?? 0, start: result.start?.slice(0, 10) ?? "", end: result.end?.slice(0, 10) ?? "" })}</div>
                  {live && job.state === "succeeded" && <div className="text-good">{t("download.feedRunning")}</div>}
                  {(result.skipped?.length ?? 0) > 0 && <div className="text-warn">{t("download.noData", { list: result.skipped?.join(", ") ?? "" })}</div>}
                  <div className="flex gap-2">
                    <Link className="btn btn-primary" to={`/datasets/${result.dataset_id}`}>{t("download.viewData")}</Link>
                    <Link className="btn" to="/optimize">{t("download.backtest")}</Link>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </Page>
  );
}
