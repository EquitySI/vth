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

/** Saves a file the page made (an export) and returns where it went, or `null` when the person cancelled.
 *  In the desktop app the app's command `app_save_file` opens the system's save dialog and writes the bytes to the path
 *  picked there; the page sends the bytes and a suggested name, never a path. In a browser the file is handed to the
 *  browser as a download of that name (the browser decides where it goes), and the name comes back. */
export async function saveFile(name: string, contents: string | Uint8Array | Blob, type = "application/octet-stream"): Promise<string | null> {
  if (isDesktop()) {
    const bytes =
      typeof contents === "string" ? new TextEncoder().encode(contents) : contents instanceof Blob ? new Uint8Array(await contents.arrayBuffer()) : contents;
    const { invoke } = await import("@tauri-apps/api/core");
    return invoke<string | null>("app_save_file", bytes, { headers: { "X-Vt-File-Name": encodeURIComponent(name) } });
  }
  const blob = contents instanceof Blob ? contents : new Blob([contents as BlobPart], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
  return name;
}

/** The hosts a link of the app may open, over https only: GitHub (the release page of an update, a plugin's support page).
 *  The desktop app allows the same list twice, in its capability (`opener:allow-open-url`) and in `src/links.rs`. */
export const EXTERNAL_HOSTS: readonly string[] = ["github.com"];

/** `address` as a URL when a link may open it: https, a host of {@link EXTERNAL_HOSTS}, the default port, no user name. */
export function externalUrl(address: string): URL | null {
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    return null;
  }
  const plain = url.protocol === "https:" && url.port === "" && url.username === "" && url.password === "";
  return plain && EXTERNAL_HOSTS.includes(url.hostname) ? url : null;
}

/** Opens a page outside the app: the system browser in the desktop app (the opener plugin), a new tab in a browser.
 *  Only addresses {@link externalUrl} accepts are opened; for any other it opens nothing and answers `false`. */
export async function openExternal(address: string): Promise<boolean> {
  const url = externalUrl(address);
  if (url === null) return false;
  if (isDesktop()) {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("plugin:opener|open_url", { url: url.href });
    return true;
  }
  window.open(url.href, "_blank", "noopener");
  return true;
}
