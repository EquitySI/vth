// The data of the Setup screen (S-32, Spec 16 section 18.29, desktop app only): which `vth` program the
// desktop app runs, and the home folder it keeps its data in. The source is not a `vth` command but the two
// commands of the desktop app itself, `app_status` and `app_set_config` (web/src/api/desktop.ts). The web
// is served by a running `vth` and the phone talks to it, so neither has this screen (Spec 16 row 35).

export interface SetupVersion {
  version: string;
  engine: string;
  python: string;
}

export interface SetupView {
  /** The `vth` program the app found or was given. Null: none yet, so the first thing to do is choose one. */
  cli: string | null;
  /** The home folder: the app's own data directory unless a person changed it (APP-04). */
  home: string;
  /** What `vth version` answered. Null: the program did not answer (with a `cli`, that is the error state). */
  version: SetupVersion | null;
}

/** What a person typed: both paths, as `app_set_config` takes them. */
export interface SetupConfig {
  cli: string;
  home: string;
}

export interface SetupApi {
  /** `app_status`: the program, the home and what the program answers to `version`. */
  status(signal?: AbortSignal): Promise<SetupView>;
  /** `app_set_config`, then `app_status` again: the answer is what the program says now. A failed write
   * rejects with the message of the desktop app. */
  save(config: SetupConfig, signal?: AbortSignal): Promise<SetupView>;
  /** The system dialog that picks the vth file: its path, or null when cancelled. */
  pickFile(): Promise<string | null>;
  /** The system dialog that picks the home folder: its path, or null when cancelled. */
  pickFolder(): Promise<string | null>;
}
