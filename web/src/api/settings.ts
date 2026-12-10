/** The `vth` commands of the settings area: one function per command the UI uses. */
import { ApiError as DesignError, type ErrorView } from "../design/contract/common";
import { DATA_SETTINGS, type DataCacheStatus, type DataSettingKey, type DataSettings, type DataSettingsView, type InstallEvent, type InstallResult, type InstallState, type SettingFrom, type VersionInfo } from "../design/contract/settings";
import { ApiError, errorText, flag, run, stream } from "./cli";
import { appInstallUpdate, isDesktop } from "./desktop";
import { type DoneHook, startJob } from "./jobs";
import type { UpdateCheck, UpdateOutcome } from "./settings-types";
import { transport } from "./transport";

export * from "./settings-types";

export const versionInfo = () => run<VersionInfo>(["version"]);

/** A failed call as the design's screens read it: the CLI message verbatim, and the problems it lists. A call that
 * never reached the PC reads as a network failure. Re-reading is harmless for every call a screen retries. */
export function asScreenError(error: unknown, command: string | null = null): DesignError {
  if (error instanceof DesignError) {
    return error;
  }
  if (error instanceof ApiError) {
    return new DesignError({
      code: error.kind,
      message: error.message,
      problems: error.problems.map((message) => ({ field: "", message })),
      retryable: true,
      command,
    });
  }
  const view: ErrorView = { code: "NETWORK", message: errorText(error), problems: [], retryable: true, command };
  return new DesignError(view);
}

/** Runs a call so that it fails with an error the screens can show. */
export async function viewed<T>(call: () => Promise<T>, command: string | null = null): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asScreenError(error, command);
  }
}

// -- update (`vth update check`, `vth update install`) ----------------------------------------

/** Asks the server whether a newer release is published; `force` skips its 15-minute cache. */
export const updateCheck = (force = false) => run<UpdateCheck>(["update", "check", ...flag("force", force)]);

/** Starts `vth update install` as a job; its `result` is an `UpdateOutcome`. */
export const startUpdateInstall = (label: string, onDone?: DoneHook) =>
  startJob("update", label, ["update", "install"], { onDone });

// -- the streamed install, kept outside the screen so that leaving Settings does not lose a running one ----------

let install: InstallState = { state: "idle", message: null };
let running: Promise<InstallResult> | null = null;

/** What this page knows of the install: running while its stream is open, then how it ended. */
export const installState = (): InstallState => install;

/** Tests only: forget the install between cases. */
export function resetInstall(): void {
  install = { state: "idle", message: null };
  running = null;
}

const MB = 1_048_576;

/** A line of the `update install` stream as the screen shows it. */
export function installEventOf(event: Record<string, unknown>): InstallEvent | null {
  if (event.event !== "progress") {
    return null;
  }
  const percent = typeof event.percent === "number" ? Math.max(0, Math.min(100, Math.round(event.percent))) : null;
  const stage = typeof event.stage === "string" ? event.stage : "";
  const label = typeof event.label === "string" ? event.label : "";
  const message = [stage, label].filter(Boolean).join(": ");
  return { percent, message: message || "Installing..." };
}

async function installOnPc(onEvent: (event: InstallEvent) => void): Promise<InstallResult> {
  const handle = await stream(["update", "install"], (event) => {
    const step = installEventOf(event);
    if (step) {
      install = { state: "running", message: step.message };
      onEvent(step);
    }
  });
  const envelope = await handle.done;
  if (!envelope.ok) {
    throw asScreenError(new ApiError(envelope.error?.code ?? "ERROR", envelope.error?.message ?? "the install failed", envelope.error?.details?.problems ?? []), "update install");
  }
  const outcome = (envelope.data ?? {}) as Partial<UpdateOutcome>;
  const message = outcome.message ?? "";
  // A run that changed nothing (already the newest, or not a wheel installation) is said as it is, not as an install.
  if (outcome.updated !== true) {
    throw asScreenError(new ApiError("NOT_UPDATED", message || "Nothing was installed."), "update install");
  }
  return { version: outcome.version ?? "", message };
}

async function installOnDesktop(onEvent: (event: InstallEvent) => void): Promise<InstallResult> {
  const result = await appInstallUpdate((event) => {
    const total = event.content_length;
    const percent = total ? Math.min(100, Math.round((100 * event.downloaded) / total)) : null;
    const message = total
      ? `Downloaded ${(event.downloaded / MB).toFixed(1)} of ${(total / MB).toFixed(1)} MB`
      : `Downloaded ${(event.downloaded / MB).toFixed(1)} MB`;
    install = { state: "running", message };
    onEvent({ percent, message });
  });
  return {
    version: result.version,
    restart_app: result.restart_required,
    message: `The app updated to ${result.version}`,
  };
}

/** Installs the newest release: `update install` on the PC (streamed), the app's own updater on the desktop. A second
 * call while one runs returns the one that runs; nothing is installed twice at once. */
export function installUpdate(onEvent: (event: InstallEvent) => void): Promise<InstallResult> {
  if (running) {
    return running;
  }
  install = { state: "running", message: null };
  const job = (isDesktop() ? installOnDesktop(onEvent) : installOnPc(onEvent)).then(
    (result) => {
      install = { state: "done", message: result.message };
      return result;
    },
    (error: unknown) => {
      const failure = asScreenError(error, isDesktop() ? null : "update install");
      install = { state: "failed", message: failure.view.message };
      throw failure;
    },
  );
  running = job;
  const clear = () => {
    running = null;
  };
  job.then(clear, clear);
  return job;
}

// -- the data settings and the cache (S-38, Spec 27 section 12.7) -----------------------------

/** `data cache status` (`vt.data.cache.status.v1`): the cache of the answering process and of the other live ones. */
export const dataCacheStatus = () => run<DataCacheStatus>(["data", "cache", "status"]);

/** What `config show` says of the three settings of the data section: the value and where it comes from. */
type ConfigShow = DataSettings & { from: Record<DataSettingKey, SettingFrom> };

export const configShow = () => run<ConfigShow>(["config", "show"]);

/** The data section as the screen reads it: the cache of every process, the three values and each one's source. */
export async function dataSettingsView(): Promise<DataSettingsView> {
  const [status, config] = await Promise.all([dataCacheStatus(), configShow()]);
  const settings: DataSettings = { cache_budget_mb: config.cache_budget_mb, sql_memory_mb: config.sql_memory_mb, sql_timeout_s: config.sql_timeout_s };
  return { status, settings, from: config.from, saving: false };
}

/** The argv of `data cache set` for the values that changed. */
export const dataCacheSetArgv = (change: Partial<DataSettings>): string[] => [
  "data",
  "cache",
  "set",
  ...(Object.keys(DATA_SETTINGS) as DataSettingKey[]).flatMap((key) => (change[key] === undefined ? [] : [DATA_SETTINGS[key].option, String(change[key])])),
];

/** `data cache set`, then the section read again. A value out of range is refused with `CONFIG_ERROR`: the error's problem
 * names the option, so the screen says it under its field. */
export async function setDataSettings(change: Partial<DataSettings>): Promise<DataSettingsView> {
  const envelope = await (await transport()).run(dataCacheSetArgv(change));
  if (!envelope.ok) {
    const error = envelope.error;
    const option = typeof error?.details?.option === "string" ? error.details.option : null;
    const message = error?.message ?? "the settings were not saved";
    throw new DesignError({
      code: error?.code ?? "ERROR",
      message,
      problems: option ? [{ field: option, message }] : [],
      retryable: false,
      command: "data cache set",
    });
  }
  return dataSettingsView();
}

/** `data cache clear`: the cache of the process that answers, then the section read again. */
export async function clearDataCache(): Promise<DataSettingsView> {
  await run(["data", "cache", "clear"]);
  return dataSettingsView();
}
