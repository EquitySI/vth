import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../../api/cli";
import {
  autoEval,
  type EvalCheck,
  type EvalError,
  type EvalMetrics,
  type EvalRecord,
  setAutoEval,
  useTurnEvals,
} from "../../api/evals";
import { useI18n } from "../../lib/i18n";

type MetricKey = keyof EvalMetrics;

interface MetricSpec {
  key: MetricKey;
  label: string;
  percent: boolean;
  /** +1: higher is better, -1: lower is better, 0: no colour. */
  better: 1 | -1 | 0;
}

/** Quant terms stay English in every locale. */
const METRICS: MetricSpec[] = [
  { key: "sharpe_ratio", label: "Sharpe", percent: false, better: 1 },
  { key: "cagr", label: "CAGR", percent: true, better: 1 },
  { key: "max_drawdown", label: "Max DD", percent: true, better: 1 },
  { key: "win_rate", label: "Win rate", percent: true, better: 1 },
  { key: "turnover", label: "Turnover", percent: false, better: 0 },
];

const isError = (v: unknown): v is EvalError =>
  typeof v === "object" && v !== null && "code" in v && "message" in v;

const metricsOf = (v: EvalMetrics | EvalError | null): EvalMetrics | null => (v && !isError(v) ? v : null);

function digits(spec: MetricSpec): number {
  return spec.key === "sharpe_ratio" ? 2 : 1;
}

/** One value: Sharpe with 2 decimals, the percent metrics with 1, turnover with 1; null is "n/a". */
export function formatMetric(spec: MetricSpec, value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "n/a";
  const shown = spec.percent ? value * 100 : value;
  const sign = signed && shown > 0 ? "+" : "";
  return `${sign}${shown.toFixed(digits(spec))}${spec.percent ? "%" : ""}`;
}

/** "good", "bad" or "" for a delta: max drawdown is better closer to 0, which is a higher value. */
export function deltaTone(spec: MetricSpec, delta: number | null): "good" | "bad" | "" {
  if (delta === null || delta === 0 || spec.better === 0) return "";
  return delta * spec.better > 0 ? "good" : "bad";
}

function CausalBadge({ check }: { check: EvalCheck | EvalError | null }) {
  if (!check || isError(check) || check.causal === null) return null;
  return (
    <span data-testid="eval-causal" className={`badge ${check.causal ? "up" : "down"}`}>
      {check.causal ? "PASS" : "FAIL"}
    </span>
  );
}

export function EvalBadge({ record }: { record: EvalRecord }) {
  const { t } = useI18n();
  const tone = record.state === "done" ? "up" : record.state === "failed" || record.state === "timeout" ? "down" : "";
  return (
    <span className="inline-flex items-center gap-1">
      <span data-testid="eval-state" className={`badge ${tone}`}>{t(`evals.state.${record.state}`)}</span>
      <CausalBadge check={record.check} />
    </span>
  );
}

function MetricRow({ spec, record }: { spec: MetricSpec; record: EvalRecord }) {
  const { t } = useI18n();
  const after = metricsOf(record.after)?.[spec.key] ?? null;
  const beforeMetrics = metricsOf(record.before);
  const before = beforeMetrics?.[spec.key] ?? null;
  const delta = after !== null && before !== null ? after - before : null;
  const tone = deltaTone(spec, delta);
  return (
    <tr data-testid={`eval-metric-${spec.key}`}>
      <th scope="row" className="pr-3 text-left font-normal text-muted">{spec.label}</th>
      <td className="pr-3 text-right font-mono">{formatMetric(spec, after)}</td>
      <td className="pr-3 text-right font-mono text-muted">{beforeMetrics ? formatMetric(spec, before) : t("evals.new")}</td>
      <td data-testid={`eval-delta-${spec.key}`} className={`text-right font-mono ${tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : ""}`}>
        {delta === null ? "" : formatMetric(spec, delta, true)}
      </td>
    </tr>
  );
}

function RecordCard({ record }: { record: EvalRecord }) {
  const { t } = useI18n();
  return (
    <div data-testid={`eval-record-${record.id}`} className="flex flex-col gap-1.5 rounded-lg border border-line bg-bg/50 p-2.5 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono font-semibold text-fg">{record.alpha}</span>
        <span className="font-mono text-muted">{record.file}</span>
        <EvalBadge record={record} />
      </div>
      {record.state !== "done" && record.reason && (
        <p data-testid="eval-reason" className="whitespace-pre-wrap text-muted">{record.reason}</p>
      )}
      {record.state === "done" && (
        <table className="w-fit">
          <thead>
            <tr className="text-muted">
              <th />
              <th className="pr-3 text-right font-normal">{t("evals.after")}</th>
              <th className="pr-3 text-right font-normal">{t("evals.before")}</th>
              <th className="text-right font-normal">±</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map((spec) => (
              <MetricRow key={spec.key} spec={spec} record={record} />
            ))}
          </tbody>
        </table>
      )}
      {record.benchmark && (
        <p className="text-[11px] text-muted">
          {t("evals.benchmark", { run: record.benchmark.run_id, dataset: record.benchmark.dataset ?? "-" })}
        </p>
      )}
    </div>
  );
}

/** The Eval Delta card of one reply: every record of the session whose `message_id` is the reply's. */
export function EvalDeltaCard({ sessionId, messageId }: { sessionId: string | null | undefined; messageId: string }) {
  const { t } = useI18n();
  const query = useTurnEvals(sessionId);
  const records = (query.data?.evals ?? []).filter((r) => r.message_id === messageId);
  if (records.length === 0) return null;
  return (
    <section data-testid={`eval-card-${messageId}`} aria-label={t("evals.title")} className="mt-2 flex flex-col gap-2 rounded-xl border border-line bg-panel p-3">
      <header className="flex items-center gap-2 text-xs">
        <span className="font-semibold text-fg">{t("evals.title")}</span>
        <span className="text-muted">{t("evals.changedDuringTurn")}</span>
      </header>
      {records.map((r) => (
        <RecordCard key={r.id} record={r} />
      ))}
    </section>
  );
}

/** The Eval column of a schedule run: the state and badge of the records of that run's reply. */
export function EvalCell({ sessionId, messageId }: { sessionId: string | null; messageId: string | null }) {
  const query = useTurnEvals(messageId ? sessionId : null);
  const records = (query.data?.evals ?? []).filter((r) => r.message_id === messageId);
  if (records.length === 0) return <>-</>;
  return (
    <span className="flex flex-col gap-1">
      {records.map((r) => (
        <span key={r.id} className="inline-flex items-center gap-1" title={r.reason ?? undefined}>
          <span className="font-mono">{r.alpha}</span>
          <EvalBadge record={r} />
        </span>
      ))}
    </span>
  );
}

/** The switch on the Alphas page: off by default, and only this click turns it on. */
export function AutoEvalSwitch() {
  const { t } = useI18n();
  const qc = useQueryClient();
  const query = useQuery({ queryKey: ["alpha-auto-eval"], queryFn: autoEval, retry: false });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const on = query.data?.enabled ?? false;
  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      const answer = await setAutoEval(!on);
      qc.setQueryData(["alpha-auto-eval"], answer);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div data-testid="auto-eval" className="flex flex-col gap-1 rounded-xl border border-line bg-panel p-3 text-xs">
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={on} disabled={busy || query.isLoading} onChange={() => void toggle()} aria-label={t("evals.switch")} />
        <span className="font-semibold text-fg">{t("evals.switch")}</span>
        <span data-testid="auto-eval-state" className={`badge ${on ? "warn" : ""}`}>{t(on ? "evals.on" : "evals.off")}</span>
      </label>
      <p className="text-muted">{t("evals.switchWarning")}</p>
      {error && <p data-testid="auto-eval-error" className="whitespace-pre-wrap text-bad">{error}</p>}
    </div>
  );
}
