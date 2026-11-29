import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { tradesOf } from "../api/commands";
import { useEquity, useRun } from "../api/hooks";
import { Chart } from "../components/Chart";
import { Page } from "../components/Layout";
import { stateLabel } from "../components/JobProgress";
import { MetricsGrid } from "../components/MetricsGrid";
import { WalkForwardPanel, walkOf } from "../components/WalkForward";
import { useI18n } from "../lib/i18n";

export function RunDetail() {
  const { t } = useI18n();
  const { id } = useParams();
  const run = useRun(id);
  const equity = useEquity(id);
  const [page, setPage] = useState(1);
  const trades = useQuery({
    queryKey: ["trades", id, page],
    enabled: !!id,
    queryFn: () => tradesOf(id!, page, 25) as Promise<{ total: number; columns: string[]; rows: (string | number | null)[][] }>,
  });

  const eq = equity.data;
  const lines = useMemo(
    () => (eq ? [{ name: t("shared.equity"), color: "#4c8dff", area: true, times: eq.datetime as string[], values: eq.equity as number[] }] : []),
    [eq, t],
  );
  const dd = useMemo(
    () => (eq ? [{ name: t("shared.drawdown"), color: "#ff6b6b", area: true, times: eq.datetime as string[], values: eq.drawdown as number[] }] : []),
    [eq, t],
  );
  const exposure = useMemo(
    () => (eq ? [{ name: t("shared.grossExposure"), color: "#f5b84b", times: eq.datetime as string[], values: eq.gross_exposure as number[] }] : []),
    [eq, t],
  );

  if (run.isLoading) return <Page title={t("runDetail.title")}>{t("shared.loading")}</Page>;
  if (!run.data) return <Page title={t("runDetail.title")}>{t("runDetail.notFound")}</Page>;
  const r = run.data;
  const request = r.request as { alpha?: string; params?: Record<string, unknown> };
  const walk = walkOf(r.metrics as Record<string, unknown> | null);

  return (
    <Page
      title={t("runDetail.titleId", { id: r.id })}
      actions={
        r.alpha && (
          <Link className="btn" to={`/alphas/${r.alpha}`}>
            {t("runDetail.openAlpha")}
          </Link>
        )
      }
    >
      <div className="mb-4 text-sm text-muted">
        {r.alpha} · {r.dataset} · {r.profile} · {r.created} · {r.duration_ms} ms · {stateLabel(t, r.state)}
        {request.params && Object.keys(request.params).length > 0 && ` · ${JSON.stringify(request.params)}`}
      </div>
      {r.error && <pre className="mb-4 whitespace-pre-wrap text-sm text-bad">{r.error}</pre>}
      {walk ? (
        <WalkForwardPanel walk={walk} objective={String((r.metrics as Record<string, unknown>).objective ?? "")} />
      ) : (
        <MetricsGrid metrics={r.metrics} />
      )}
      <div className="card mt-4 p-3"><div className="mb-1 text-xs text-muted">{walk ? t("runDetail.oosEquity") : t("shared.equity")}</div><Chart lines={lines} height={280} /></div>
      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <div className="card p-3"><div className="mb-1 text-xs text-muted">{t("shared.drawdown")}</div><Chart lines={dd} height={180} /></div>
        <div className="card p-3"><div className="mb-1 text-xs text-muted">{t("shared.grossExposure")}</div><Chart lines={exposure} height={180} /></div>
      </div>
      <div className="card mt-4 overflow-hidden">
        <div className="px-3 py-2 text-xs text-muted">{t("runDetail.trades", { n: trades.data?.total ?? 0 })}</div>
        <table className="grid">
          <thead><tr>{(trades.data?.columns ?? []).map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {(trades.data?.rows ?? []).map((row, i) => (
              <tr key={i}>{row.map((v, j) => <td key={j}>{typeof v === "number" ? Number(v.toFixed(6)) : String(v ?? "")}</td>)}</tr>
            ))}
          </tbody>
        </table>
        <div className="flex justify-end gap-2 p-2">
          <button className="btn" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t("shared.prev")}</button>
          <button className="btn" disabled={page * 25 >= (trades.data?.total ?? 0)} onClick={() => setPage(page + 1)}>{t("shared.next")}</button>
        </div>
      </div>
      <details className="card mt-4 p-3 text-sm">
        <summary className="cursor-pointer text-muted">{t("runDetail.diagnostics")}</summary>
        <pre className="mt-2 overflow-auto text-xs">{JSON.stringify({ diagnostics: r.diagnostics, request: r.request, events: r.events }, null, 2)}</pre>
      </details>
    </Page>
  );
}
