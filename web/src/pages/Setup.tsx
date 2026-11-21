import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { appSetConfig, appStatus, pickFile, pickFolder } from "../api/desktop";
import { Page } from "../components/Layout";

/** Desktop only: where `pbt` is and where the data lives. Shown first when `pbt` is not found. */
export function Setup() {
  const status = useQuery({ queryKey: ["app-status"], queryFn: appStatus, retry: false });
  const qc = useQueryClient();
  const nav = useNavigate();
  const [pbt, setPbt] = useState("");
  const [home, setHome] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    if (status.data) {
      setPbt((p) => p || status.data.pbt || "");
      setHome((h) => h || status.data.home);
    }
  }, [status.data]);

  const save = async () => {
    try {
      await appSetConfig(pbt.trim() || null, home.trim() || null);
      await qc.invalidateQueries();
      const next = await appStatus();
      setNote(next.pbt ? `Using ${next.pbt}${next.version ? ` (version ${next.version.version})` : ""}.` : "pbt was not found at that path.");
      if (next.pbt) nav("/");
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <Page title="Setup" sub="The app runs the pbt command line program for every action.">
      <div className="card max-w-2xl space-y-4 p-4">
        {!status.data?.pbt && (
          <div className="rounded-md border border-bad p-3 text-sm text-bad">
            pbt was not found. Install it with <code>pip install vector-trading</code> (or build the wheel with <code>maturin build</code>),
            then pick the <code>pbt</code> file below, or leave the path empty to search the PATH.
          </div>
        )}
        <label className="block text-sm">
          <span className="text-muted">Path of pbt</span>
          <div className="mt-1 flex gap-2">
            <input className="input flex-1" value={pbt} placeholder="search PATH" onChange={(e) => setPbt(e.target.value)} />
            <button className="btn" onClick={async () => setPbt((await pickFile()) ?? pbt)}>Browse…</button>
          </div>
        </label>
        <label className="block text-sm">
          <span className="text-muted">Data directory (alphas, datasets, runs)</span>
          <div className="mt-1 flex gap-2">
            <input className="input flex-1" value={home} onChange={(e) => setHome(e.target.value)} />
            <button className="btn" onClick={async () => setHome((await pickFolder()) ?? home)}>Browse…</button>
          </div>
        </label>
        <div className="flex items-center gap-3">
          <button className="btn btn-primary" onClick={() => void save()}>Save and check</button>
          {note && <span className="text-sm text-muted">{note}</span>}
        </div>
      </div>
    </Page>
  );
}
