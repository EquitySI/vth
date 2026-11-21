import { useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw, Trash2, Upload } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { errorText } from "../api/client";
import { deleteDataset, importDataset, makeSample, startRefresh } from "../api/commands";
import { useDatasets } from "../api/hooks";
import { Page } from "../components/Layout";
import { useLiveIds } from "../components/Live";

export function Datasets() {
  const datasets = useDatasets();
  const qc = useQueryClient();
  const nav = useNavigate();
  const live = useLiveIds();
  const [error, setError] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["datasets"] });

  return (
    <Page
      title="Datasets"
      actions={
        <>
          <Link className="btn btn-primary" to="/datasets/download"><Download size={14} /> Download data</Link>
          <button className="btn" onClick={async () => { try { await makeSample(); await refresh(); } catch (e) { setError(errorText(e)); } }}>Sample data</button>
          <label className="btn cursor-pointer">
            <Upload size={14} /> Upload
            <input
              type="file"
              accept=".parquet,.csv"
              className="hidden"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                const id = file.name.replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_.-]/g, "_");
                const bytes = new Uint8Array(await file.arrayBuffer());
                let binary = "";
                for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
                try {
                  await importDataset(id, file.name, btoa(binary));
                  setError("");
                } catch (err) {
                  setError(errorText(err));
                }
                await refresh();
              }}
            />
          </label>
        </>
      }
    >
      {error && <pre className="mb-3 whitespace-pre-wrap text-sm text-bad">{error}</pre>}
      <div className="card overflow-hidden">
        <table className="grid">
          <thead><tr><th>Dataset</th><th>Source</th><th>Rows</th><th>Symbols</th><th>Interval</th><th>Period</th><th /></tr></thead>
          <tbody>
            {(datasets.data ?? []).map((d) => (
              <tr key={d.id} className="cursor-pointer hover:bg-panel2" onClick={() => d.valid && nav(`/datasets/${d.id}`)}>
                <td><Link className="text-accent" to={`/datasets/${d.id}`} onClick={(e) => e.stopPropagation()}>{d.id}</Link>{live.has(d.id) && <span className="ml-2 rounded bg-good/20 px-1 text-[10px] text-good" title="Realtime feed running">● live</span>}{!d.valid && <span className="ml-2 text-bad">{d.problems.join(", ")}</span>}</td>
                <td className="text-muted">{d.source ? `${d.source}${d.market ? " / " + d.market : ""}` : "file"}</td>
                <td>{d.rows?.toLocaleString()}</td>
                <td className="max-w-xs truncate text-muted" title={d.symbols.join(", ")}>{d.symbols.length <= 4 ? d.symbols.join(", ") : `${d.symbols.slice(0, 3).join(", ")} +${d.symbols.length - 3}`}</td>
                <td>{d.interval}</td>
                <td className="text-muted">{d.start?.slice(0, 10)} → {d.end?.slice(0, 10)}</td>
                <td className="whitespace-nowrap text-right" onClick={(e) => e.stopPropagation()}>
                  {d.refreshable && <button className="mr-3 text-muted hover:text-accent" title="Refresh to now" onClick={() => startRefresh(d.id, () => void refresh())}><RefreshCw size={14} /></button>}
                  <button className="text-muted hover:text-bad" title="Delete" onClick={async () => { if (!confirm(`Delete ${d.id}?`)) return; await deleteDataset(d.id); await refresh(); }}><Trash2 size={14} /></button>
                </td>
              </tr>
            ))}
            {datasets.data?.length === 0 && <tr><td colSpan={7} className="text-muted">No datasets yet. <Link className="text-accent" to="/datasets/download">Download data</Link> or create sample data.</td></tr>}
          </tbody>
        </table>
      </div>
    </Page>
  );
}
