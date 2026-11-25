import { useMutation } from "@tanstack/react-query";
import { GitCompare } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { compareRuns } from "../api/commands";
import { useDatasets, useLibrary, useRuns } from "../api/hooks";
import { Chart } from "../components/Chart";
import { stateLabel } from "../components/JobProgress";
import { Page } from "../components/Layout";
import { Badge, Empty, Loading, Modal, Segmented } from "../components/ui";
import { ago, colorOf, metric, metricTone } from "../lib/format";
import { useI18n } from "../lib/i18n";
import { useQs } from "../lib/query";

type State = "" | "succeeded" | "failed" | "cancelled";
const SIZE = 25;

/** The backtests that were run, newest first. Tick up to six to overlay their equity curves in a dialog. */
export function Runs() {
  const { t } = useI18n();
  const q = useQs();
  const alpha = q.get("alpha"), dataset = q.get("dataset"), state = q.get("state") as State;
  const page = Number(q.get("page") || 1);
  const runs = useRuns({ alpha: alpha || undefined, dataset: dataset || undefined, state: state || undefined, page, page_size: SIZE });
  const lib = useLibrary();
  const datasets = useDatasets();
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const compare = useMutation({ mutationFn: () => compareRuns(selected, 1500) });
  const lines = useMemo(() => {
    const eq = compare.data?.equity as Record<string, (string | number | null)[]> | undefined;
    if (!eq) return [];
    // every curve starts at 1.0 so runs with different capital compare
    return selected.map((id, i) => {
      const v = (eq[id] ?? []) as (number | null)[];
      const first = v.find((x) => x != null) as number | undefined;
      return { name: id, color: colorOf(i), times: eq.datetime as string[], values: v.map((x) => (x == null || !first ? null : (x as number) / first)) };
    });
  }, [compare.data, selected]);
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id].slice(-6)));
  const rows = runs.data?.runs ?? [];
  const total = runs.data?.total ?? 0;
  const set = (patch: Record<string, string | null>) => q.set({ ...patch, page: null });

  return (
    <Page
      title={t("nav.runs")}
      sub={t("runs.sub")}
      actions={<button className="btn btn-primary" disabled={selected.length < 2} onClick={() => { compare.mutate(); setOpen(true); }}><GitCompare size={14} /> {t("runs.compare", { n: selected.length })}</button>}
    >
      <div className="card flex flex-wrap items-center gap-2.5 p-3">
        <select className="input !w-56" aria-label={t("shared.alpha")} value={alpha} onChange={(e) => set({ alpha: e.target.value })}>
          <option value="">{t("runs.everyAlpha")}</option>
          {(lib.data ?? []).map((a) => <option key={a.name}>{a.name}</option>)}
        </select>
        <select className="input !w-56" aria-label={t("shared.dataset")} value={dataset} onChange={(e) => set({ dataset: e.target.value })}>
          <option value="">{t("runs.everyDataset")}</option>
          {(datasets.data ?? []).map((d) => <option key={d.id}>{d.id}</option>)}
        </select>
        <Segmented<State> label={t("shared.state")} value={state} onChange={(v) => set({ state: v })} options={[{ id: "", label: t("runs.stateAll") }, { id: "succeeded", label: t("runs.stateSucceeded") }, { id: "failed", label: t("runs.stateFailed") }, { id: "cancelled", label: t("runs.stateCancelled") }]} />
        {selected.length > 0 && <button className="chip" onClick={() => setSelected([])}>{t("runs.clearTicks")}</button>}
        <span className="ml-auto text-muted">{t("runs.total", { n: total.toLocaleString() })}</span>
      </div>
      <div className="card overflow-x-auto">
        <table className="grid">
          <thead><tr><th style={{ width: 34 }} /><th>{t("shared.run")}</th><th>{t("shared.alpha")}</th><th>{t("runs.colDatasetProfile")}</th><th className="r">{t("shared.return")}</th><th className="r">{t("shared.sharpe")}</th><th className="r">{t("shared.maxDd")}</th><th className="r">{t("shared.trades")}</th><th>{t("shared.state")}</th><th>{t("shared.created")}</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const m = (r.metrics ?? {}) as Record<string, number | null>;
              return (
                <tr key={r.id} className={selected.includes(r.id) ? "sel" : ""}>
                  <td className="c"><input type="checkbox" aria-label={t("runs.compareAria", { id: r.id })} checked={selected.includes(r.id)} onChange={() => toggle(r.id)} /></td>
                  <td><Link className="mono text-accent" to={`/runs/${r.id}`}>{r.id}</Link></td>
                  <td><Link className="font-medium hover:text-accent" to={`/alphas?open=${r.alpha}`}>{r.alpha}</Link></td>
                  <td><div>{r.dataset}</div><div className="text-[11px] text-faint">{r.profile}</div></td>
                  <td className={`num r ${metricTone("total_return", m.total_return)}`}>{metric("total_return", m.total_return)}</td>
                  <td className={`num r ${metricTone("sharpe_ratio", m.sharpe_ratio)}`}>{metric("sharpe_ratio", m.sharpe_ratio)}</td>
                  <td className="num r">{metric("max_drawdown", m.max_drawdown)}</td>
                  <td className="num r">{metric("trades", m.trades)}</td>
                  <td><Badge kind={r.state === "succeeded" ? "up" : r.state === "failed" ? "down" : ""} title={r.error ?? ""}>{stateLabel(t, r.state)}</Badge></td>
                  <td className="whitespace-nowrap text-muted" title={r.created}>{ago(r.created)}</td>
                </tr>
              );
            })}
            {runs.isLoading && <tr><td colSpan={10}><Loading label={t("shared.loading")} /></td></tr>}
            {!runs.isLoading && rows.length === 0 && <tr><td colSpan={10}><Empty>{t("runs.empty")}</Empty></td></tr>}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-end gap-2 text-muted">
        <span>{t("runs.page", { page, pages: Math.max(1, Math.ceil(total / SIZE)) })}</span>
        <button className="btn btn-sm" disabled={page <= 1} onClick={() => q.set({ page: String(page - 1) })}>{t("shared.prev")}</button>
        <button className="btn btn-sm" disabled={page * SIZE >= total} onClick={() => q.set({ page: String(page + 1) })}>{t("shared.next")}</button>
      </div>
      {open && (
        <Modal title={t("runs.compareTitle")} width={1000} onClose={() => setOpen(false)}>
          {compare.isPending ? <Loading label={t("shared.loading")} /> : (
            <>
              <p className="mb-3 text-muted">{t("runs.compareAbout")}</p>
              <Chart lines={lines} height={340} />
              <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs">{selected.map((id, i) => <span key={id}><i className="swatch" style={{ background: colorOf(i) }} /><span className="mono">{id}</span> {rows.find((r) => r.id === id)?.alpha}</span>)}</div>
            </>
          )}
        </Modal>
      )}
    </Page>
  );
}
