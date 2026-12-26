import { useEffect, useRef, useState } from "react";
import { applyOtaUpdate, checkAppUpdate, installAppUpdate, type AppInstallOutcome, type AppUpdateCheck, type OtaOutcome } from "../../features/settings/updateControl";

// The update of this app (Spec 30 section 6.10.10): the newest published release and, when the build has it, an update over the
// air. The one request it makes goes out when the person presses the button; a download is checked before the installer opens.

export interface AppUpdateState {
  busy: "check" | "install" | "ota" | null;
  check: AppUpdateCheck | null;
  /** What the last install did. */
  outcome: { of: "install"; result: AppInstallOutcome } | { of: "ota"; result: OtaOutcome } | null;
}

export interface AppUpdate extends AppUpdateState {
  onCheck: () => void;
  onInstall: () => void;
  onOta: () => void;
}

const NOTHING: AppUpdateState = { busy: null, check: null, outcome: null };

export function useAppUpdate(): AppUpdate {
  const [state, setState] = useState(NOTHING);
  const busy = useRef(false);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  // One action at a time; the functions of updateControl never throw.
  const run = (what: NonNullable<AppUpdateState["busy"]>, before: Partial<AppUpdateState>, work: () => Promise<Partial<AppUpdateState>>) => {
    if (busy.current) {
      return;
    }
    busy.current = true;
    setState((now) => ({ ...now, outcome: null, ...before, busy: what }));
    void work().then((after) => {
      busy.current = false;
      if (here.current) {
        setState((now) => ({ ...now, ...after, busy: null }));
      }
    });
  };

  const { check } = state;
  return {
    ...state,
    onCheck: () => run("check", { check: null }, async () => ({ check: await checkAppUpdate() })),
    onInstall: () => {
      if (check) {
        run("install", {}, async () => ({ outcome: { of: "install", result: await installAppUpdate(check) } }));
      }
    },
    onOta: () => run("ota", {}, async () => ({ outcome: { of: "ota", result: await applyOtaUpdate() } })),
  };
}
