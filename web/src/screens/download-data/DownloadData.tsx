import { useQuery } from "@tanstack/react-query";
import { Flag, ListPlus, Search, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { errorText } from "../../api/client";
import { sourceGroups, sourceSymbols, startDownload, startLive } from "../../api/commands";
import { useSources } from "../../api/hooks";
import { cancelJob } from "../../api/jobs";
import { useJobStream } from "../../api/sse";
import { useAddressState } from "../../components/workspace/useAddressState";
import { Button, Notice, ProgressBar, Screen, Segmented, Skeleton, Stack } from "../../design/primitives";
import { useI18n } from "../../lib/i18n";
import { PlacedLine, PlacementBlock } from "../workers/placement/PlacementBlock";
import { usePlacement, type PlacementWiring } from "../workers/placement/usePlacement";
import { batchProblems, batchRequest, panelName, templateName, type BatchRow } from "./batch";
import { ListDownload, type ListDownloadApi } from "./ListDownload";

// S-14: the download form (Spec 16 section 18.14, Spec 27 section 14.1), in two kinds. A broker market's dataset
// (`?dataset=<id>`, the list's Download): the symbols of its list, all or the missing ones, checked before Start. A venue
// that is no broker market: pick a source and a market, the symbols, the range and the name of the dataset, then download;
// the source, market and bar size are in the address. The form validates before it sends; a cancelled download leaves the
// dataset as it was.

const YEAR = 365 * 86400_000;
const day = (ms: number) => new Date(ms).toISOString().slice(0, 10);

/** The sources whose symbols are case-sensitive: a DEX pool id holds a base58 or hex address (`solana:58oQ…`), which
 *  upper-casing breaks. A ticker typed for any other source is upper-cased. */
const CASE_KEPT = new Set(["dex"]);

/** The symbols typed in the form for `source`: split on spaces, commas and semicolons, trimmed, and upper-cased unless
 *  the source's symbols are case-sensitive. */
export function typedSymbols(text: string, source: string): string[] {
  const items = text.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean);
  return CASE_KEPT.has(source) ? items : items.map((s) => s.toUpperCase());
}

/** The form's own address keys, at the defaults the form starts with. */
export const FORM_DEFAULTS = { source: "dnse", market: "hose", interval: "1d" };

export interface DownloadDataProps {
  /** Go to an address of the app. */
  navigate: (address: string) => void;
  /** "Run on": where the download runs (DIST-06); none draws no control and runs it here. */
  placement?: PlacementWiring | undefined;
  /** The calls of a market's dataset download; the app's own when left out. */
  listApi?: ListDownloadApi | undefined;
  now?: (() => string) | undefined;
}

type Kind = "list" | "venue";

const PAGE_DEFAULTS = { dataset: "" };
const today = () => new Date().toISOString();

export function DownloadData({ navigate, placement, listApi, now = today }: DownloadDataProps) {
  const [address, setAddress] = useAddressState(PAGE_DEFAULTS);
  const [kind, setKind] = useState<Kind>(address.dataset ? "list" : "venue");
  // Back or a link that names a dataset opens its form.
  useEffect(() => {
    if (address.dataset) {
      setKind("list");
    }
  }, [address.dataset]);
  const pick = (value: string) => {
    if (value === "venue") {
      setAddress({ dataset: "" }, { replace: true });
      setKind("venue");
    } else {
      setKind("list");
    }
  };
  return (
    <Screen title="Download new data" back={{ label: "Datasets", onPress: () => navigate("/research/datasets") }}>
      <Stack gap={4}>
        <Stack direction="row">
          <Segmented
            label="What to download"
            value={kind}
            options={[
              { value: "list", label: "A market's symbol list" },
              { value: "venue", label: "Symbols of a venue" },
            ]}
            onChange={pick}
          />
        </Stack>
        {kind === "list" ? (
          <ListDownload api={listApi} now={now} dataset={address.dataset} onDataset={(dataset) => setAddress({ dataset }, { replace: true })} navigate={navigate} placement={placement} />
        ) : (
          <VenueDownload placement={placement} />
        )}
      </Stack>
    </Screen>
  );
}

function VenueDownload({ placement }: { placement?: PlacementWiring | undefined }) {
  const { t } = useI18n();
  const sources = useSources();
  const [address, setAddress] = useAddressState(FORM_DEFAULTS);
  const [sourceId, setSourceId] = useState(address.source);
  const [marketId, setMarketId] = useState(address.market);
  const [interval, setInterval_] = useState(address.interval);
  const [start, setStart] = useState(day(Date.now() - 3 * YEAR));
  const [end, setEnd] = useState("");
  const [name, setName] = useState("");
  const [mode, setMode] = useState("replace");
  const [scale, setScale] = useState("");
  const [live, setLive] = useState(true);
  const [picked, setPicked] = useState<string[]>([]);
  const [batch, setBatch] = useState<BatchRow[]>([]);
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceId, marketId]);
  useEffect(() => {
    if (batch.length === 0) setName(`${sourceId}_${marketId}_${interval}`.replace(/[^A-Za-z0-9_.-]/g, "_"));
    // batch is read but not a dependency: a batch keeps its dataset name while the user browses other sources
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceId, marketId, interval]);

  // The source, the market and the bar size are the address's: a reload or a copied link brings the same form. They are
  // written once the sources are known, so a market that the source lacks is corrected first.
  const known = sources.data !== undefined;
  useEffect(() => {
    if (known) {
      setAddress({ source: sourceId, market: marketId, interval }, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [known, sourceId, marketId, interval]);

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
  const fromSources = [...new Set(batch.length ? batch.map((r) => r.source) : [sourceId])].join(",");
  const ask = useMemo(() => ({ kind: "data_download" as const, datasets: [], source: fromSources }), [fromSources]);
  const place = usePlacement(placement, ask);
  const placed = place?.placed;
  const notice = job.log.find((line) => line.startsWith("placement: "));
  const dispatched = (job.result as { dispatch?: unknown } | null)?.dispatch;
  useEffect(() => {
    placed?.(dispatched ?? notice);
  }, [placed, dispatched, notice]);
  const result = job.result as { dataset_id?: string; rows?: number; symbols?: string[]; start?: string; end?: string; skipped?: string[]; size_bytes?: number; live?: boolean; live_job_id?: string } | null;

  const toggle = (s: string) => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : [...p, s]));
  const addManual = () => {
    const items = typedSymbols(manual, sourceId);
    setPicked((p) => [...new Set([...p, ...items])]);
    setManual("");
  };
  const shown = symbols.data ?? [];
  const allShown = shown.length > 0 && shown.every((s) => picked.includes(s.symbol));
  const profile = market?.profile;
  const clamp = useMemo(() => interval !== "1d" && sourceId === "vietnam", [interval, sourceId]);

  const addToBatch = () => {
    const have = new Set(batch.map((r) => `${r.source}\n${r.market}\n${r.symbol}`));
    const added = picked
      .filter((s) => !have.has(`${sourceId}\n${marketId}\n${s}`))
      .map((s) => ({ source: sourceId, market: marketId, symbol: s, name: s, scale: scale ? Number(scale) : null }));
    setBatch([...batch, ...added]);
    setPicked([]);
  };
  const rename = (i: number, value: string) => setBatch(batch.map((r, k) => (k === i ? { ...r, name: value } : r)));
  const problems = useMemo(() => batchProblems(batch), [batch]);
  const problemCount = problems.filter(Boolean).length;
  const lacking = useMemo(() => {
    const venues = new Map(batch.map((r) => [`${r.source}\n${r.market}`, r]));
    return [...venues.values()].filter((r) => {
      const m = sources.data?.find((s) => s.id === r.source)?.markets.find((x) => x.id === r.market);
      return m !== undefined && !m.intervals.includes(interval);
    });
  }, [batch, sources.data, interval]);
  const ready = batch.length ? problemCount === 0 && lacking.length === 0 : picked.length > 0;

  const sent = useRef(false);
  const submit = async () => {
    if (sent.current || (place?.view.blocked ?? null) !== null) return;
    sent.current = true;
    setError("");
    const what = batch.length ? batchRequest(batch) : { source: sourceId, market: marketId, symbols: picked, scale: scale ? Number(scale) : null };
    try {
      setJobId(
        startDownload(
          { ...what, interval, start: start || null, end: end || null, dataset_id: name, mode, live, on: place?.args },
          `download ${name}`,
          (job) => {
            if (job.state === "succeeded" && live) startLive(name); // keep the dataset current
          },
        ),
      );
    } catch (e) {
      setError(errorText(e));
    } finally {
      sent.current = false;
    }
  };
  const stop = () => jobId && cancelJob(jobId);

  return (
    <>
      <div className="grid gap-4 xl:grid-cols-[1fr_24rem]">
        <div className="space-y-4">
          <div className="card p-4">
            <div className="mb-2 text-xs font-medium uppercase text-muted">{t("download.step1")}</div>
            {sources.isLoading && <Skeleton label="Loading the sources" shape="rows" rows={4} />}
            {sources.isError && <Notice tone="danger" title="The sources did not load" action={{ label: "Try again", onPress: () => void sources.refetch() }}>{errorText(sources.error)}</Notice>}
            <div className="mb-3 flex flex-wrap gap-2">
              {(sources.data ?? []).map((s) => (
                <button key={s.id} className={`btn ${s.id === sourceId ? "border-accent text-accent" : ""}`} onClick={() => setSourceId(s.id)}>
                  {s.markets.some((m) => m.domestic) && <Flag size={13} className="text-warn" />} {s.name}
                </button>
              ))}
            </div>
            <div data-testid="market-cards" className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-2">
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
            {vn.some((s) => s.id === "dnse") && sourceId !== "dnse" && <div className="mt-2 text-xs text-muted">{t("download.vnBefore")} <button className="text-accent" onClick={() => setSourceId("dnse")}>{t("download.vnMarket")}</button>.</div>}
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
              {symbols.isLoading && <div className="p-3"><Skeleton label="Loading the symbols" shape="rows" rows={4} /></div>}
              {symbols.isError && <div className="p-3"><Notice tone="danger" title="The symbols did not load" action={{ label: "Try again", onPress: () => void symbols.refetch() }}>{errorText(symbols.error)}</Notice></div>}
              {!symbols.isLoading && !symbols.isError && shown.length === 0 && <div className="p-3 text-sm text-muted">{sourceId === "yahoo" ? t("download.searchOrType") : t("download.noSymbols")}</div>}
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
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button className="btn" disabled={!picked.length} onClick={addToBatch}><ListPlus size={14} /> {t("download.addToBatch")}</button>
              {batch.length > 0 && picked.length > 0 && <span className="text-xs text-warn">{t("download.batchPending", { n: picked.length })}</span>}
            </div>
          </div>

          {batch.length > 0 && (
            <section className="card p-4" aria-label={t("download.batchTitle", { n: batch.length })}>
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-medium uppercase text-muted">{t("download.batchTitle", { n: batch.length })}</div>
                <div className="flex flex-wrap gap-3 text-xs">
                  <button className="text-muted hover:text-accent" onClick={() => setBatch(batch.map((r) => ({ ...r, name: templateName(r.symbol, r.source) })))}>{t("download.applyTemplateAll")}</button>
                  <button className="text-muted hover:text-accent" onClick={() => setBatch(batch.map((r) => ({ ...r, name: r.symbol })))}>{t("download.resetNameAll")}</button>
                  <button className="text-muted hover:text-bad" onClick={() => setBatch([])}>{t("shared.clear")}</button>
                </div>
              </div>
              <div className="mb-2 text-xs text-muted">{t("download.batchAbout")}</div>
              <div className="max-h-80 overflow-auto rounded-md border border-line">
                <table className="grid">
                  <thead><tr><th>{t("download.batchColSource")}</th><th>{t("download.batchColRaw")}</th><th>{t("download.batchColName")}</th><th /></tr></thead>
                  <tbody>
                    {batch.map((r, i) => {
                      const problem = problems[i];
                      return (
                        <tr key={`${r.source}\n${r.market}\n${r.symbol}`} className={problem ? "bg-bad/10" : ""}>
                          <td className="text-muted">{r.source} / {r.market}</td>
                          <td className="font-medium">{r.symbol}</td>
                          <td>
                            <input className={`input ${problem ? "border-bad" : ""}`} aria-label={t("download.nameAria", { symbol: r.symbol, source: r.source })} aria-invalid={problem !== null} value={r.name} onChange={(e) => rename(i, e.target.value)} />
                            {problem && <div className="mt-0.5 text-xs text-bad">{problem === "collision" ? t("download.batchCollision", { name: panelName(r) }) : t("download.batchInvalid")}</div>}
                          </td>
                          <td className="whitespace-nowrap text-right text-xs">
                            <button className="mr-2 text-muted hover:text-accent" onClick={() => rename(i, templateName(r.symbol, r.source))}>{t("download.applyTemplate")}</button>
                            <button className="mr-2 text-muted hover:text-accent" onClick={() => rename(i, r.symbol)}>{t("download.resetName")}</button>
                            <button className="text-muted hover:text-bad" onClick={() => setBatch(batch.filter((_, k) => k !== i))} aria-label={t("download.removeRowAria", { symbol: r.symbol, source: r.source })}><X size={12} /></button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {lacking.map((r) => <div key={`${r.source}\n${r.market}`} className="mt-2 text-xs text-bad">{t("download.batchNoInterval", { source: r.source, market: r.market, interval })}</div>)}
            </section>
          )}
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
            {problemCount > 0 && <div className="text-xs text-bad">{t("download.batchProblems", { n: problemCount })}</div>}
            {place && <PlacementBlock model={place.model} view={place.view} on={place.on} />}
            <Button
              fill
              icon="download"
              label={batch.length ? t("download.btnBatch", { n: batch.length }) : picked.length ? t(picked.length > 1 ? "download.btnOther" : "download.btnOne", { n: picked.length }) : t("download.btn")}
              busy={running}
              disabled={!ready || !name || running || (place?.view.blocked ?? null) !== null}
              onPress={() => submit()}
            />
            {place?.view.blocked ? <div className="text-xs text-bad">{place.view.blocked}</div> : null}
            {error && <Notice tone="danger" title="The download did not start">{error}</Notice>}
            {place && <PlacedLine model={place.model} on={place.on} />}
          </div>

          {job.state !== "idle" && (
            <div className="card space-y-3 p-4" aria-label={t("download.progressAria")}>
              <div className="flex items-baseline justify-between">
                <span className="text-sm font-medium">{running ? t("download.downloading") : job.state === "succeeded" ? t("download.complete") : job.state === "cancelled" ? t("runs.stateCancelled") : t("runs.stateFailed")}</span>
                <span className="text-2xl font-semibold tabular-nums">{job.percent.toFixed(0)}%</span>
              </div>
              <ProgressBar label={`Progress of the download of ${name}`} value={job.percent / 100} />
              {running && <Button size="sm" variant="secondary" icon="stop" label={t("jobProgress.stop")} onPress={stop} />}
              {job.state === "cancelled" && <div className="text-sm text-muted">{`The partial download was discarded. ${name} is as it was.`}</div>}
              {running && (
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="rounded bg-panel2 p-1.5"><div className="text-muted">{t("download.requests")}</div><div className="text-sm">{String(job.info.chunks_done ?? 0)} / {String(job.info.chunks_total ?? "–")}</div></div>
                  <div className="rounded bg-panel2 p-1.5"><div className="text-muted">{t("shared.rows")}</div><div className="text-sm">{Number(job.info.rows ?? 0).toLocaleString()}</div></div>
                  <div className="rounded bg-panel2 p-1.5"><div className="text-muted">{t("download.now")}</div><div className="truncate text-sm">{String(job.info.symbol ?? "")}</div></div>
                </div>
              )}
              {job.log.length > 0 && <div className="max-h-24 overflow-auto font-mono text-[11px] text-muted">{job.log.slice(-8).map((l, i) => <div key={i}>{l}</div>)}</div>}
              {job.state === "failed" && <Notice tone="danger" title="The download failed">{`${job.error?.message ?? "The server gave no reason."} ${name} is as it was: nothing was written.`}</Notice>}
              {job.state === "succeeded" && result && (
                <div className="space-y-2 text-sm">
                  <div>{t("download.resultLine", { rows: result.rows?.toLocaleString() ?? "", symbols: result.symbols?.length ?? 0, start: result.start?.slice(0, 10) ?? "", end: result.end?.slice(0, 10) ?? "" })}</div>
                  {live && job.state === "succeeded" && <div className="text-good">{t("download.feedRunning")}</div>}
                  {(result.skipped?.length ?? 0) > 0 && <div className="text-warn">{t("download.noData", { list: result.skipped?.join(", ") ?? "" })}</div>}
                  <div className="flex gap-2">
                    <Link className="btn btn-primary" to={`/research/datasets/${result.dataset_id}`}>{t("download.viewData")}</Link>
                    <Link className="btn" to="/research/optimize">{t("download.backtest")}</Link>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
