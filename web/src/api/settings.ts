/** The `vth` commands of the settings area: one function per command the UI uses. */
import { flag, run } from "./cli";
import { type DoneHook, startJob } from "./jobs";
import type { UpdateCheck } from "./settings-types";

export * from "./settings-types";

export const versionInfo = () => run<{ version: string; engine: string; python: string }>(["version"]);

// -- update (`vth update check`, `vth update install`) ----------------------------------------

/** Asks the server whether a newer release is published; `force` skips its 15-minute cache. */
export const updateCheck = (force = false) => run<UpdateCheck>(["update", "check", ...flag("force", force)]);

/** Starts `vth update install` as a job; its `result` is an `UpdateOutcome`. */
export const startUpdateInstall = (label: string, onDone?: DoneHook) =>
  startJob("update", label, ["update", "install"], { onDone });
