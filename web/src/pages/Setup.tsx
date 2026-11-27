import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { appSetConfig, appStatus, pickFile, pickFolder } from "../api/desktop";
import { Page } from "../components/Layout";
import { rich, useI18n } from "../lib/i18n";

/** Desktop only: where `vth` is and where the data lives. Shown first when `vth` is not found. */
export function Setup() {
  const { t } = useI18n();
  const status = useQuery({ queryKey: ["app-status"], queryFn: appStatus, retry: false });
  const qc = useQueryClient();
  const nav = useNavigate();
  const [cli, setCli] = useState("");
  const [home, setHome] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    if (status.data) {
      setCli((c) => c || status.data.cli || "");
      setHome((h) => h || status.data.home);
    }
  }, [status.data]);

  const save = async () => {
    try {
      await appSetConfig(cli.trim() || null, home.trim() || null);
      await qc.invalidateQueries();
      const next = await appStatus();
      setNote(next.cli ? (next.version ? t("setup.usingVersion", { path: next.cli, version: next.version.version }) : t("setup.using", { path: next.cli })) : t("setup.notFoundAtPath"));
      if (next.cli) nav("/");
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <Page title={t("setup.title")} sub={t("setup.sub")}>
      <div className="card max-w-2xl space-y-4 p-4">
        {!status.data?.cli && (
          <div className="rounded-md border border-bad p-3 text-sm text-bad">
            {rich(t("setup.notFound"))}
          </div>
        )}
        <label className="block text-sm">
          <span className="text-muted">{t("setup.pbtPath")}</span>
          <div className="mt-1 flex gap-2">
            <input className="input flex-1" value={cli} placeholder={t("setup.pbtPlaceholder")} onChange={(e) => setCli(e.target.value)} />
            <button className="btn" onClick={async () => setCli((await pickFile()) ?? cli)}>{t("common.browse")}</button>
          </div>
        </label>
        <label className="block text-sm">
          <span className="text-muted">{t("setup.dataDir")}</span>
          <div className="mt-1 flex gap-2">
            <input className="input flex-1" value={home} onChange={(e) => setHome(e.target.value)} />
            <button className="btn" onClick={async () => setHome((await pickFolder()) ?? home)}>{t("common.browse")}</button>
          </div>
        </label>
        <div className="flex items-center gap-3">
          <button className="btn btn-primary" onClick={() => void save()}>{t("setup.save")}</button>
          {note && <span className="text-sm text-muted">{note}</span>}
        </div>
      </div>
    </Page>
  );
}
