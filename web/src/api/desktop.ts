/** The few things only the desktop app has: where `vth` is and which folder holds the data.
 *  Everything else the app does goes through the same commands as the browser. */

export const isDesktop = (): boolean => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export interface AppStatus {
  cli: string | null;
  home: string;
  version: { version: string; engine: string; python: string } | null;
}

export async function appStatus(): Promise<AppStatus> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<AppStatus>("app_status");
}

export async function appSetConfig(cli: string | null, home: string | null): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("app_set_config", { cli, home });
}

/** Asks for a folder with the system dialog; `null` when cancelled. */
export async function pickFolder(): Promise<string | null> {
  const { open } = await import("@tauri-apps/plugin-dialog");
  const chosen = await open({ directory: true, multiple: false });
  return typeof chosen === "string" ? chosen : null;
}

/** Asks for a file with the system dialog; `null` when cancelled. */
export async function pickFile(): Promise<string | null> {
  const { open } = await import("@tauri-apps/plugin-dialog");
  const chosen = await open({ directory: false, multiple: false });
  return typeof chosen === "string" ? chosen : null;
}

/** What `app_check_update` answers: the app version and, when one is published, the newer one. */
export interface DesktopUpdateStatus {
  current_version: string;
  available: boolean;
  version: string | null;
  date: string | null;
  body: string | null;
}

/** One event of `app_install_update`; `content_length` is null when the server does not send it. */
export interface DesktopUpdateEvent {
  event: "started" | "progress" | "finished";
  content_length: number | null;
  downloaded: number;
  chunk_length?: number;
}

export interface DesktopInstallResult {
  installed: boolean;
  version: string;
  restart_required: boolean;
}

/** Asks the app's updater whether a newer release is published. It installs nothing. */
export async function appCheckUpdate(): Promise<DesktopUpdateStatus> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<DesktopUpdateStatus>("app_check_update");
}

/** Downloads, verifies and installs the newer release; `onEvent` gets the download progress. */
export async function appInstallUpdate(onEvent: (e: DesktopUpdateEvent) => void): Promise<DesktopInstallResult> {
  const { Channel, invoke } = await import("@tauri-apps/api/core");
  const channel = new Channel<DesktopUpdateEvent>();
  channel.onmessage = onEvent;
  return invoke<DesktopInstallResult>("app_install_update", { onEvent: channel });
}

/** Ends the running `vth` calls and relaunches the app. */
export async function appRestart(): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("app_restart");
}

/** Shows one system notification through the app's own command `app_notify`, which hands it to the operating system's
 *  notification service on this machine and sends nothing elsewhere. The app clips the title to 120 characters and the
 *  body to 400. The window needs no permission for it: it is the app's command, not the plugin's. */
export async function notify(title: string, body: string): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("app_notify", { title, body });
}
