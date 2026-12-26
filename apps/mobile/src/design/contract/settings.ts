import type { IsoTime } from "./common";

// What the Settings of the app read from the computer it is on: its versions, and its update.

/** `version` */
export interface VersionInfo {
  version: string;
  engine: string;
  python: string;
}

/** How vth was installed there: only a wheel is changed by `update install`. */
export type InstallMode = "pip_wheel" | "editable_git" | "frozen_sidecar";

/** `update check` */
export interface UpdateInfo {
  current_version: string;
  /** null: no release is published. */
  latest_version: string | null;
  update_available: boolean;
  install_mode: InstallMode;
  published_at: IsoTime | null;
  /** Plain text, may be long. */
  notes: string;
}

/** Why a check or an install did not end. `unsupported`: that computer lets no phone do it. `connection`: no answer, so
 * nobody knows how an install ended. */
export type UpdateFailure = { kind: "unsupported" } | { kind: "connection" } | { kind: "command"; message: string };

export interface InstallProgress {
  stage: string;
  percent: number;
  label: string;
}

export interface InstallResult {
  updated: boolean;
  version: string;
  restart_required: boolean;
  install_mode: InstallMode;
  message: string;
}

/** The update of the computer, step by step. Nothing starts by itself. */
export type UpdateFlow =
  | { step: "idle" }
  | { step: "checking" }
  | { step: "checked"; info: UpdateInfo }
  | { step: "check-failed"; failure: UpdateFailure }
  | { step: "installing"; info: UpdateInfo; progress: InstallProgress | null }
  | { step: "ended"; result: InstallResult }
  | { step: "install-failed"; failure: UpdateFailure };
