import { Link } from "react-router-dom";
import { useAlphas, useDatasets, useRuns } from "../api/hooks";
import { Page } from "../components/Layout";

export function Overview() {
  const runs = useRuns({ page: 1, page_size: 8 });
  const alphas = useAlphas();
  const datasets = useDatasets();
  return (
    <Page title="Overview">
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <Link to="/alphas" className="card p-4 hover:border-accent"><div className="text-2xl font-semibold">{alphas.data?.length ?? 0}</div><div className="text-sm text-muted">alphas</div></Link>
        <Link to="/datasets" className="card p-4 hover:border-accent"><div className="text-2xl font-semibold">{datasets.data?.length ?? 0}</div><div className="text-sm text-muted">datasets</div></Link>
        <Link to="/runs" className="card p-4 hover:border-accent"><div className="text-2xl font-semibold">{runs.data?.total ?? 0}</div><div className="text-sm text-muted">runs</div></Link>
      </div>
      <div className="card overflow-hidden">
        <div className="px-3 py-2 text-xs text-muted">Recent runs</div>
        <table className="grid">
          <tbody>
            {(runs.data?.runs ?? []).map((r) => (
              <tr key={r.id}>
                <td><Link className="text-accent" to={`/runs/${r.id}`}>{r.id}</Link></td>
                <td>{r.alpha}</td>
                <td className="text-muted">{r.dataset}</td>
                <td className={r.state === "failed" ? "text-bad" : "text-muted"}>{r.state}</td>
                <td className="text-muted">{r.created}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  );
}
