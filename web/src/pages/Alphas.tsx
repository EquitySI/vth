import { Plus } from "lucide-react";
import { useEffect } from "react";
import { Link } from "react-router-dom";
import { errorText } from "../api/client";
import { useLibrary } from "../api/hooks";
import { Dossier } from "../components/alphas/Dossier";
import { AutoEvalSwitch } from "../components/evals/EvalDeltaCard";
import { Library } from "../components/alphas/Library";
import { PoolPanel } from "../components/alphas/PoolPanel";
import { Page } from "../components/Layout";
import { Loading, Tabs } from "../components/ui";
import { useI18n } from "../lib/i18n";
import { useQs } from "../lib/query";

type Tab = "library" | "pool";
const KEY = "vt-pool";

export function Alphas() {
  const { t } = useI18n();
  const lib = useLibrary();
  const q = useQs();
  const tab = (q.get("tab") || "library") as Tab;
  const open = q.get("open");
  // the pool lives in the address (a link shares it) and is remembered for the next visit
  const fromUrl = q.list("pool");
  useEffect(() => {
    if (fromUrl.length === 0) {
      try {
        const saved = (localStorage.getItem(KEY) ?? "").split(",").filter(Boolean);
        if (saved.length) q.set({ pool: saved.join(",") });
      } catch { /* no storage */ }
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const setPool = (ids: string[]) => {
    q.set({ pool: ids.join(",") });
    try { localStorage.setItem(KEY, ids.join(",")); } catch { /* no storage */ }
  };
  const rows = lib.data ?? [];
  const names = new Set(rows.map((r) => r.name));
  const pool = fromUrl.filter((n) => names.has(n) || !lib.data);
  const row = open ? rows.find((r) => r.name === open) : undefined;

  return (
    <Page
      title={t("nav.alphas")}
      sub={t("alphas.sub")}
      actions={<Link className="btn btn-primary" to="/alphas/new"><Plus size={14} /> {t("alphas.new")}</Link>}
    >
      <div className="flex flex-wrap items-center gap-3">
        <Tabs<Tab> value={tab} onChange={(v) => q.set({ tab: v === "library" ? null : v })} options={[{ id: "library", label: t("alphas.tabLibrary"), n: rows.length }, { id: "pool", label: t("alphas.tabPool"), n: pool.length }]} />
        {pool.length > 0 && tab === "library" && (
          <span className="flex items-center gap-2 text-muted">{t("alphas.inPool", { n: pool.length })}<button className="chip on" onClick={() => q.set({ tab: "pool" })}>{t("alphas.compare")}</button><button className="chip" onClick={() => setPool([])}>{t("shared.clear")}</button></span>
        )}
      </div>
      <AutoEvalSwitch />
      {lib.isLoading && <Loading label={t("shared.loading")} />}
      {lib.isError && <pre className="whitespace-pre-wrap text-bad">{errorText(lib.error)}</pre>}
      {lib.data && tab === "library" && <Library rows={rows} pool={pool} onPool={setPool} onOpen={(n) => q.set({ open: n })} />}
      {lib.data && tab === "pool" && <PoolPanel pool={pool} onPool={setPool} onOpen={(n) => q.set({ open: n })} />}
      {row && (
        <Dossier
          row={row}
          inPool={pool.includes(row.name)}
          onPool={(add) => setPool(add ? [...pool, row.name] : pool.filter((x) => x !== row.name))}
          onClose={() => q.set({ open: null })}
          onDeleted={() => q.set({ open: null })}
        />
      )}
    </Page>
  );
}
