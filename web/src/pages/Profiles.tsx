import { useEffect, useState } from "react";
import { validateProfile } from "../api/commands";
import { useProfiles } from "../api/hooks";
import { Page } from "../components/Layout";
import { useI18n } from "../lib/i18n";

export function Profiles() {
  const { t } = useI18n();
  const profiles = useProfiles();
  const [yaml, setYaml] = useState("market_id: my_market\ncurrency: USD\ntimezone: UTC\ntrading_sessions: [\"00:00-24:00\"]\ntrading_days_per_year: 365\nallow_short: false\nlot_size: 0.001\ntaker_fee_bps: 10\n");
  const [result, setResult] = useState<{ valid: boolean; problems: string[] } | null>(null);

  useEffect(() => {
    const timer = setTimeout(async () => {
      try {
        const r = await validateProfile(yaml);
        setResult(r as { valid: boolean; problems: string[] });
      } catch {
        setResult(null);
      }
    }, 400);
    return () => clearTimeout(timer);
  }, [yaml]);

  return (
    <Page title={t("profiles.title")}>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card overflow-hidden">
          <table className="grid">
            <thead><tr><th>{t("profiles.colId")}</th><th>{t("profiles.colFees")}</th><th>{t("profiles.colShort")}</th><th>{t("profiles.colStatus")}</th></tr></thead>
            <tbody>
              {(profiles.data ?? []).map((p) => {
                const prof = p.profile as Record<string, unknown> | null;
                return (
                  <tr key={p.id}>
                    <td>{p.id}{p.builtin && <span className="ml-2 text-xs text-muted">{t("profiles.builtin")}</span>}</td>
                    <td>{prof ? `${prof.taker_fee_bps} / ${prof.maker_fee_bps}` : ""}</td>
                    <td>{prof ? String(prof.allow_short) : ""}</td>
                    <td className={p.valid ? "text-good" : "text-bad"} title={p.problems.join("\n")}>{p.valid ? t("profiles.valid") : t("profiles.problems", { n: p.problems.length })}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="card p-3">
          <div className="mb-1 text-xs text-muted">{t("profiles.validate")}</div>
          <textarea className="input h-56 font-mono text-xs" value={yaml} onChange={(e) => setYaml(e.target.value)} />
          {result && (result.valid ? <div className="mt-2 text-sm text-good">{t("profiles.validProfile")}</div> : (
            <ul className="mt-2 list-disc pl-5 text-sm text-bad">{result.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
          ))}
        </div>
      </div>
    </Page>
  );
}
