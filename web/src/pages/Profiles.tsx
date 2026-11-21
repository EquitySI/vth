import { useEffect, useState } from "react";
import { api, unwrap } from "../api/client";
import { useProfiles } from "../api/hooks";
import { Page } from "../components/Layout";

export function Profiles() {
  const profiles = useProfiles();
  const [yaml, setYaml] = useState("market_id: my_market\ncurrency: USD\ntimezone: UTC\ntrading_sessions: [\"00:00-24:00\"]\ntrading_days_per_year: 365\nallow_short: false\nlot_size: 0.001\ntaker_fee_bps: 10\n");
  const [result, setResult] = useState<{ valid: boolean; problems: string[] } | null>(null);

  useEffect(() => {
    const t = setTimeout(async () => {
      try {
        const r = await unwrap(api.POST("/api/v1/profiles/validate", { body: { yaml } }));
        setResult(r as { valid: boolean; problems: string[] });
      } catch {
        setResult(null);
      }
    }, 400);
    return () => clearTimeout(t);
  }, [yaml]);

  return (
    <Page title="Market profiles">
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card overflow-hidden">
          <table className="grid">
            <thead><tr><th>Id</th><th>Fees (bps)</th><th>Short</th><th>Status</th></tr></thead>
            <tbody>
              {(profiles.data ?? []).map((p) => {
                const prof = p.profile as Record<string, unknown> | null;
                return (
                  <tr key={p.id}>
                    <td>{p.id}{p.builtin && <span className="ml-2 text-xs text-muted">built-in</span>}</td>
                    <td>{prof ? `${prof.taker_fee_bps} / ${prof.maker_fee_bps}` : ""}</td>
                    <td>{prof ? String(prof.allow_short) : ""}</td>
                    <td className={p.valid ? "text-good" : "text-bad"} title={p.problems.join("\n")}>{p.valid ? "valid" : `${p.problems.length} problems`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="card p-3">
          <div className="mb-1 text-xs text-muted">Validate a profile (YAML)</div>
          <textarea className="input h-56 font-mono text-xs" value={yaml} onChange={(e) => setYaml(e.target.value)} />
          {result && (result.valid ? <div className="mt-2 text-sm text-good">Valid profile.</div> : (
            <ul className="mt-2 list-disc pl-5 text-sm text-bad">{result.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
          ))}
        </div>
      </div>
    </Page>
  );
}
