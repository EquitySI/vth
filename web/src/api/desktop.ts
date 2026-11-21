/** The few things only the desktop app has: where `pbt` is and which folder holds the data.
 *  Everything else the app does goes through the same commands as the browser. */

export const isDesktop = (): boolean => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export interface AppStatus {
  pbt: string | null;
  home: string;
  version: { version: string; engine: string; python: string } | null;
}

export async function appStatus(): Promise<AppStatus> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<AppStatus>("app_status");
}

export async function appSetConfig(pbt: string | null, home: string | null): Promise<void> {
  const { invoke } = await import("@tauri-apps/api/core");
  await invoke("app_set_config", { pbt, home });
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
