import { useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorText, unwrap } from "../api/client";
import { useAlphas } from "../api/hooks";
import { Page } from "../components/Layout";

const TEMPLATES = ["blank", "momentum", "mean_reversion", "cross_sectional"];

export function Alphas() {
  const alphas = useAlphas();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [template, setTemplate] = useState("momentum");
  const [error, setError] = useState("");

  const create = async () => {
    try {
      await unwrap(api.POST("/api/v1/alphas", { body: { name, template } }));
      await qc.invalidateQueries({ queryKey: ["alphas"] });
      nav(`/alphas/${name}`);
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <Page title="Alphas">
      <div className="card mb-5 flex flex-wrap items-end gap-3 p-4">
        <label className="text-sm">
          <span className="mb-0.5 block text-xs text-muted">New alpha</span>
          <input className="input w-56" placeholder="my_alpha" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="text-sm">
          <span className="mb-0.5 block text-xs text-muted">Template</span>
          <select className="input w-44" value={template} onChange={(e) => setTemplate(e.target.value)}>
            {TEMPLATES.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <button className="btn btn-primary" onClick={() => void create()} disabled={!name}>
          <Plus size={14} /> Create
        </button>
        {error && <pre className="w-full whitespace-pre-wrap text-sm text-bad">{error}</pre>}
      </div>
      <div className="card overflow-hidden">
        <table className="grid">
          <thead><tr><th>Name</th><th>Description</th><th>Parameters</th><th>File</th><th /></tr></thead>
          <tbody>
            {(alphas.data ?? []).map((a) => (
              <tr key={`${a.name}-${a.file}`}>
                <td><Link className="text-accent" to={`/alphas/${a.name}`}>{a.name}</Link></td>
                <td>{a.error ? <span className="text-bad">{a.error.split("\n")[0]}</span> : a.description}</td>
                <td className="text-muted">{a.params.map((p) => `${p.name}=${JSON.stringify(p.default)}`).join(", ")}</td>
                <td className="text-muted">{a.file}</td>
                <td className="text-right">
                  <button
                    className="text-muted hover:text-bad"
                    title="Delete"
                    onClick={async () => {
                      if (!confirm(`Delete ${a.name}?`)) return;
                      await api.DELETE("/api/v1/alphas/{name}", { params: { path: { name: a.name } } });
                      await qc.invalidateQueries({ queryKey: ["alphas"] });
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  );
}
