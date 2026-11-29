/** The update check, the install progress and the restart, for the desktop app (its updater) and the
 *  browser (`vth update` on the server). Nothing is installed or restarted without a click. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Loader2, RefreshCw, RotateCw } from "lucide-react";
import { useRef, useState, useSyncExternalStore } from "react";
import { errorText } from "../api/cli";
import { type InstallMode, startUpdateInstall, type UpdateOutcome, updateCheck } from "../api/commands";
import { appCheckUpdate, appInstallUpdate, appRestart, isDesktop } from "../api/desktop";
import { type Job, useJob } from "../api/jobs";
import { rich, useI18n } from "../lib/i18n";
import { Modal } from "./ui";

export interface UpdateInfo {
  current: string;
  latest: string | null;
  available: boolean;
  notes: string;
  published: string | null;
  url: string | null;
  /** `desktop` installs with the app's updater; the others come from `vth update check`. */
  mode: "desktop" | InstallMode;
}

export const UPDATE_KEY = ["update-check"] as const;

/** The text of a failed call: an `Error`, or the `{ code, message }` the app's updater rejects with. */
export function failureText(e: unknown): string {
  if (e && typeof e === "object" && !(e instanceof Error) && "message" in e) {
    const { code, message } = e as { code?: unknown; message?: unknown };
    return typeof code === "string" ? `${String(message)} (${code})` : String(message);
  }
  return errorText(e);
}

export async function checkForUpdate(force: boolean): Promise<UpdateInfo> {
  if (isDesktop()) {
    const s = await appCheckUpdate();
    return {
      current: s.current_version, latest: s.version, available: s.available, notes: s.body ?? "",
      published: s.date, url: null, mode: "desktop",
    };
  }
  const s = await updateCheck(force);
  return {
    current: s.current_version, latest: s.latest_version, available: s.update_available, notes: s.notes ?? "",
    published: s.published_at, url: s.release_url, mode: s.install_mode,
  };
}

/** One check per session; the dialog's button asks again. */
export const useUpdateCheck = () =>
  useQuery({ queryKey: UPDATE_KEY, queryFn: () => checkForUpdate(false), staleTime: Infinity, retry: false, refetchOnWindowFocus: false });

/** Only a GitHub release page over https is shown as a link. */
export function safeReleaseUrl(url: string | null): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "https:" && u.hostname === "github.com" && !u.username && !u.password ? u.href : null;
  } catch {
    return null;
  }
}

// -- the install, kept outside the dialog so closing it does not lose a running install ------------

type DesktopInstall =
  | { phase: "idle" }
  | { phase: "running"; downloaded: number; total: number | null }
  | { phase: "done"; version: string; restart: boolean }
  | { phase: "failed"; message: string }
  | { phase: "restarting" };

let desktopState: DesktopInstall = { phase: "idle" };
let browserBusy = false;
let browserJobId: string | null = null;
const listeners = new Set<() => void>();
const setDesktop = (next: DesktopInstall) => {
  desktopState = next;
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
const useDesktopInstall = () => useSyncExternalStore(subscribe, () => desktopState, () => desktopState);
const useBrowserJobId = () => useSyncExternalStore(subscribe, () => browserJobId, () => browserJobId);

async function installDesktop() {
  if (desktopState.phase === "running" || desktopState.phase === "restarting") return;
  setDesktop({ phase: "running", downloaded: 0, total: null });
  try {
    const r = await appInstallUpdate((e) => setDesktop({ phase: "running", downloaded: e.downloaded, total: e.content_length }));
    setDesktop({ phase: "done", version: r.version, restart: r.restart_required });
  } catch (e) {
    setDesktop({ phase: "failed", message: failureText(e) });
  }
}

async function restartDesktop() {
  if (desktopState.phase !== "done") return;
  const before = desktopState;
  setDesktop({ phase: "restarting" });
  try {
    await appRestart();
  } catch (e) {
    setDesktop(before);
    throw e;
  }
}

function installBrowser(label: string) {
  if (browserBusy) return;
  browserBusy = true;
  browserJobId = startUpdateInstall(label, () => { browserBusy = false; });
  listeners.forEach((l) => l());
}

/** Tests only: forget the install state between cases. */
export function resetUpdateState() {
  browserBusy = false;
  browserJobId = null;
  setDesktop({ phase: "idle" });
}

const RUNNING: Job["state"][] = ["queued", "running"];
const mb = (bytes: number) => (bytes / 1_048_576).toFixed(1);

/** The `vth update install` job this page started, running or finished. */
const useBrowserInstall = (): Job | undefined => useJob(useBrowserJobId());

/** Whether an install is running, for the top bar. */
export function useInstalling(): boolean {
  const desktop = useDesktopInstall();
  const job = useBrowserInstall();
  return desktop.phase === "running" || (!!job && RUNNING.includes(job.state));
}

export function UpdateDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const check = useUpdateCheck();
  const desktop = useDesktopInstall();
  const job = useBrowserInstall();
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState("");
  const [restartError, setRestartError] = useState("");
  const asking = useRef(false);

  const again = async () => {
    if (asking.current) return;
    asking.current = true;
    setChecking(true);
    setCheckError("");
    try {
      qc.setQueryData(UPDATE_KEY, await checkForUpdate(true));
    } catch (e) {
      setCheckError(failureText(e));
    } finally {
      asking.current = false;
      setChecking(false);
    }
  };

  const restart = async () => {
    setRestartError("");
    try {
      await restartDesktop();
    } catch (e) {
      setRestartError(failureText(e));
    }
  };

  const info = check.data;
  const failed = checkError || (check.isError ? failureText(check.error) : "");
  const jobRunning = !!job && RUNNING.includes(job.state);
  const installing = desktop.phase === "running" || desktop.phase === "restarting" || jobRunning;
  const outcome = job?.state === "succeeded" ? (job.result as UpdateOutcome | null) : null;
  const installable = !!info?.available && (info.mode === "desktop" || info.mode === "pip_wheel");
  const finished = (info?.mode === "desktop" && desktop.phase === "done") || (info?.mode !== "desktop" && !!outcome?.updated);
  const link = safeReleaseUrl(info?.url ?? null);

  const install = () => {
    if (!info || !installable || installing) return;
    if (info.mode === "desktop") void installDesktop();
    else installBrowser(t("update.jobLabel", { version: info.latest ?? "" }));
  };

  const footer = (
    <div className="flex w-full flex-wrap items-center justify-end gap-2">
      <button className="btn" disabled={checking || installing} onClick={() => void again()}>
        {checking ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} {t("update.check")}
      </button>
      {installable && !finished && (
        <button className="btn btn-primary" disabled={installing || checking} onClick={install}>
          <Download size={13} /> {t("update.install")}
        </button>
      )}
      {desktop.phase === "done" && desktop.restart && info?.mode === "desktop" && (
        <button className="btn btn-primary" onClick={() => void restart()}><RotateCw size={13} /> {t("update.restart")}</button>
      )}
    </div>
  );

  return (
    <Modal title={t("update.title")} onClose={onClose} footer={footer} width={620}>
      <div className="space-y-3 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          <dt className="text-muted">{t("update.currentVersion")}</dt>
          <dd className="num" data-testid="update-current">{info?.current ?? "—"}</dd>
          <dt className="text-muted">{t("update.latestVersion")}</dt>
          <dd className="num" data-testid="update-latest">{info?.latest ?? "—"}</dd>
          {info?.published && (<><dt className="text-muted">{t("update.published")}</dt><dd className="num">{info.published}</dd></>)}
        </dl>

        {(check.isPending || checking) && <p className="text-muted">{t("update.checking")}</p>}
        {failed && !checking && <p className="rounded-md border border-bad p-2 text-bad" role="alert">{t("update.checkFailed", { message: failed })}</p>}

        {info && !checking && !failed && (
          <p>{info.latest === null ? t("update.noRelease") : info.available ? t("update.available", { version: info.latest }) : t("update.upToDate")}</p>
        )}
        {info?.mode === "editable_git" && <p className="rounded-md border border-line p-2 text-muted">{rich(t("update.editable"))}</p>}
        {info?.mode === "frozen_sidecar" && <p className="rounded-md border border-line p-2 text-muted">{t("update.sidecar")}</p>}

        {info?.latest && info.available && (
          <section className="space-y-1">
            <h3 className="font-semibold">{t("update.notes")}</h3>
            {info.notes.trim()
              ? <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-md bg-panel2 p-2 font-sans text-xs" data-testid="update-notes">{info.notes}</pre>
              : <p className="text-muted">{t("update.noNotes")}</p>}
            {link && <a className="text-accent underline" href={link} target="_blank" rel="noopener noreferrer">{t("update.releasePage")}</a>}
          </section>
        )}

        {desktop.phase === "running" && info?.mode === "desktop" && (
          <Progress
            percent={desktop.total ? (100 * desktop.downloaded) / desktop.total : null}
            label={desktop.total ? t("update.downloaded", { done: mb(desktop.downloaded), total: mb(desktop.total) }) : t("update.downloadedOnly", { done: mb(desktop.downloaded) })}
          />
        )}
        {jobRunning && job && <Progress percent={job.view.percent} label={[job.view.phase, job.view.label].filter(Boolean).join(" · ")} />}
        {installing && desktop.phase !== "restarting" && <p className="text-muted">{t("update.closeNote")}</p>}

        {desktop.phase === "failed" && info?.mode === "desktop" && <p className="text-bad" role="alert">{t("update.installFailed", { message: desktop.message })}</p>}
        {job?.state === "failed" && info?.mode !== "desktop" && <p className="text-bad" role="alert">{t("update.installFailed", { message: job.error?.message ?? "" })}</p>}
        {desktop.phase === "done" && info?.mode === "desktop" && <p className="text-good">{t("update.installedDesktop", { version: desktop.version })}</p>}
        {desktop.phase === "restarting" && <p className="text-muted">{t("update.restarting")}</p>}
        {restartError && <p className="text-bad" role="alert">{t("update.restartFailed", { message: restartError })}</p>}
        {outcome && info?.mode !== "desktop" && (
          outcome.updated
            ? <p className="text-good">{rich(t("update.installedServer", { version: outcome.version }))}</p>
            : <p className="text-muted">{outcome.message}</p>
        )}
      </div>
    </Modal>
  );
}

function Progress({ percent, label }: { percent: number | null; label: string }) {
  const { t } = useI18n();
  const width = percent === null ? 100 : Math.max(0, Math.min(100, percent));
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1 text-xs text-muted"><Loader2 size={12} className="animate-spin" /> {t("update.installing")} {label && `· ${label}`}</div>
      <div
        className="h-1.5 overflow-hidden rounded bg-panel2"
        role="progressbar"
        aria-label={t("update.installing")}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent === null ? undefined : Math.round(width)}
      >
        <div className={`h-full bg-accent transition-all ${percent === null ? "animate-pulse" : ""}`} style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}
