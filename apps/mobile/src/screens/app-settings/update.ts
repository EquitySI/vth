import type { InstallMode, InstallResult, UpdateFailure, UpdateInfo } from "../../design/contract/settings";

// The update of the computer in words.

export const MODE_TEXT: Readonly<Record<InstallMode, string>> = {
  pip_wheel: "A Python package (wheel)",
  editable_git: "A source checkout (git)",
  frozen_sidecar: "The desktop app's bundled build",
};

/** Why an update is not installed from here; null for the one kind that is. */
export const ELSEWHERE: Readonly<Record<InstallMode, { title: string; text: string } | null>> = {
  pip_wheel: null,
  editable_git: { title: "Updated with git, not from here", text: "This vth runs from a source checkout, so update it with git in its folder." },
  frozen_sidecar: { title: "The desktop app updates this build", text: "This vth is the desktop app's bundled build; the app replaces it, not this page." },
};

export const RESTART_TEXT = "Restart vth to run the new version.";

/** The newer version a check found, or null when there is none. */
export const newerOf = (info: UpdateInfo): string | null => (info.update_available ? info.latest_version : null);

/** Only a wheel is changed by the install of vth. */
export const canInstall = (info: UpdateInfo): boolean => newerOf(info) !== null && ELSEWHERE[info.install_mode] === null;

const STAGES: Readonly<Record<string, string>> = {
  starting: "Starting",
  checking: "Checking",
  downloading: "Downloading",
  verifying: "Verifying",
  installing: "Installing",
  done: "Done",
};
export const stageText = (stage: string): string => STAGES[stage] ?? "Installing";

const NOT_FROM_HERE = "This computer lets no phone update it. Update it there.";

/** What became of a check that did not end. */
export function checkFailure(failure: UpdateFailure): string {
  switch (failure.kind) {
    case "unsupported":
      return NOT_FROM_HERE;
    case "connection":
      return "The computer did not answer. Check the connection and try again.";
    case "command":
      return failure.message;
  }
}

/** What became of an install that did not end. Without an answer nobody knows, and the page says so. */
export function installFailure(failure: UpdateFailure): { title: string; text: string } {
  switch (failure.kind) {
    case "unsupported":
      return { title: "The update was not installed", text: NOT_FROM_HERE };
    case "connection":
      return { title: "The install is not confirmed", text: "The connection was lost while it ran. Check again to see which version the computer has." };
    case "command":
      return { title: "The update was not installed", text: failure.message };
  }
}

/** What an install that ended did. */
export function installEnd(result: InstallResult): { tone: "success" | "info"; title: string; text: string } {
  return result.updated
    ? { tone: "success", title: "Update installed", text: `Vector Trading ${result.version} is on the computer.${result.restart_required ? ` ${RESTART_TEXT}` : ""}` }
    : { tone: "info", title: "Nothing was installed", text: ELSEWHERE[result.install_mode]?.text ?? result.message };
}
