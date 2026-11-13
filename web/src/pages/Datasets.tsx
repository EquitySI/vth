import { type CandlestickData, ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import { useQueryClient } from "@tanstack/react-query";
import { Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, errorText, unwrap } from "../api/client";
import { useDatasets } from "../api/hooks";
import { Page } from "../components/Layout";

function Candles({ dataset, symbol }: { dataset: string; symbol: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      height: 320,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#8b95a7" },
      grid: { vertLines: { color: "#2a3140" }, horzLines: { color: "#2a3140" } },
      timeScale: { timeVisible: true },
    });
    const series = chart.addCandlestickSeries();
    let alive = true;
    void unwrap(
      api.GET("/api/v1/datasets/{dataset_id}/bars", {
        params: { path: { dataset_id: dataset }, query: { symbol, max_points: 600 } },
      }),
    ).then((b) => {
      if (!alive) return;
      const bars = b as Record<string, (string | number)[]>;
      const data: CandlestickData[] = [];
      let last = -1;
      (bars.datetime ?? []).forEach((t, i) => {
        const time = Math.floor(Date.parse(String(t)) / 1000);
        if (time <= last) return;
        last = time;
        data.push({ time: time as UTCTimestamp, open: Number(bars.open![i]), high: Number(bars.high![i]), low: Number(bars.low![i]), close: Number(bars.close![i]) });
      });
      series.setData(data);
      chart.timeScale().fitContent();
    });
    return () => {
      alive = false;
      chart.remove();
    };
  }, [dataset, symbol]);
  return <div ref={ref} />;
}

export function Datasets() {
  const datasets = useDatasets();
  const qc = useQueryClient();
  const [open, setOpen] = useState<{ id: string; symbol: string } | null>(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ dataset_id: "sample_panel", symbols: 5, bars: 1500, interval: "1h", seed: 7 });
  const refresh = () => qc.invalidateQueries({ queryKey: ["datasets"] });

  return (
    <Page title="Datasets">
      <div className="card mb-5 flex flex-wrap items-end gap-3 p-4">
        {(["dataset_id", "symbols", "bars", "interval", "seed"] as const).map((k) => (
          <label key={k} className="text-sm">
            <span className="mb-0.5 block text-xs text-muted">{k}</span>
            <input className="input w-32" value={form[k]} onChange={(e) => setForm({ ...form, [k]: k === "dataset_id" || k === "interval" ? e.target.value : Number(e.target.value) })} />
          </label>
        ))}
        <button
          className="btn btn-primary"
          onClick={async () => {
            try {
              await unwrap(api.POST("/api/v1/datasets/sample", { body: form }));
              setError("");
              await refresh();
            } catch (e) {
              setError(errorText(e));
            }
          }}
        >
          Generate sample
        </button>
        <label className="btn cursor-pointer">
          <Upload size={14} /> Upload Parquet / CSV
          <input
            type="file"
            accept=".parquet,.csv"
            className="hidden"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              const body = new FormData();
              body.append("dataset_id", file.name.replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_.-]/g, "_"));
              body.append("file", file);
              const r = await fetch("/api/v1/datasets/upload", { method: "POST", body });
              if (!r.ok) setError(((await r.json()) as { error: { message: string } }).error.message);
              else setError("");
              await refresh();
            }}
          />
        </label>
        {error && <pre className="w-full whitespace-pre-wrap text-sm text-bad">{error}</pre>}
      </div>
      <div className="card overflow-hidden">
        <table className="grid">
          <thead><tr><th>Id</th><th>Rows</th><th>Symbols</th><th>Interval</th><th>Period</th><th>Fingerprint</th><th /></tr></thead>
          <tbody>
            {(datasets.data ?? []).map((d) => (
              <tr key={d.id}>
                <td>
                  <button className="text-accent" onClick={() => d.symbols[0] && setOpen({ id: d.id, symbol: d.symbols[0] })}>{d.id}</button>
                  {!d.valid && <span className="ml-2 text-bad">{d.problems.join(", ")}</span>}
                </td>
                <td>{d.rows?.toLocaleString()}</td>
                <td className="text-muted">{d.symbols.join(", ")}</td>
                <td>{d.interval}</td>
                <td className="text-muted">{d.start?.slice(0, 10)} → {d.end?.slice(0, 10)}</td>
                <td className="font-mono text-xs text-muted">{d.fingerprint}</td>
                <td className="text-right">
                  <button className="text-muted hover:text-bad" onClick={async () => {
                    if (!confirm(`Delete ${d.id}?`)) return;
                    await api.DELETE("/api/v1/datasets/{dataset_id}", { params: { path: { dataset_id: d.id } } });
                    await refresh();
                  }}><Trash2 size={14} /></button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && (
        <div className="card mt-4 p-3">
          <div className="mb-2 flex items-center gap-2 text-sm">
            <span className="text-muted">{open.id}</span>
            <select className="input w-40" value={open.symbol} onChange={(e) => setOpen({ ...open, symbol: e.target.value })}>
              {(datasets.data?.find((d) => d.id === open.id)?.symbols ?? []).map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
          <Candles dataset={open.id} symbol={open.symbol} />
        </div>
      )}
    </Page>
  );
}
