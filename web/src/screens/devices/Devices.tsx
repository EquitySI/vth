import { useEffect, useEffectEvent, useReducer, type ReactNode } from "react";
import { PairCodeLimited, type DevicesData, type DevicesApi, type PairKind } from "../../design/contract/devices";
import type { ViewedFrom } from "../../design/contract/workers";
import { NowProvider } from "../shared/clock";
import { toErrorView, useResource } from "../shared/resource";
import { DevicesView } from "./DevicesView";
import {
  POLL_MS,
  codeExpired,
  codeOf,
  dataOf,
  devicesUi,
  initialUi,
  isEmptyData,
  newDeviceIds,
  nameProblem,
  polled,
  withCode,
  withRenamed,
  withRevoked,
} from "./devices";
import { useTicker } from "./useTicker";

// S-29: Devices. Reads `remote status` and `remote devices`, makes a code, reads the device list every 2 s
// while a code is shown, and revokes or renames a device after the question. The view draws it all.

/** The commands the screen runs. Rename is left out while no command renames a device: the row has no Rename. */
export type DevicesScreenApi = Omit<DevicesApi, "rename"> & Partial<Pick<DevicesApi, "rename">>;

export interface DevicesProps {
  api: DevicesScreenApi;
  /** The mock clock, as an ISO time. */
  now: () => string;
  /** Put text on the clipboard. The app does it; a screen never touches the browser. */
  copy: (text: string) => void;
  /** Who looks (UX-10): a remote sees the list read only. Left out: the main at its own console. */
  viewed?: ViewedFrom | undefined;
  /** Drawn first: the desktop app's own pairing with a main (DIST-07). */
  top?: ReactNode;
}

export function Devices({ api, now, copy, viewed, top }: DevicesProps) {
  const resource = useResource<DevicesData>(
    async (signal) => {
      const [status, devices] = await Promise.all([api.status(signal), api.devices(signal)]);
      return dataOf(status, devices, viewed);
    },
    { now, isEmpty: isEmptyData },
  );
  const [ui, dispatch] = useReducer(devicesUi, undefined, () => initialUi());
  const clock = useTicker(now);
  const data = resource.state.data;
  const polling = data?.code != null && !codeExpired(data.code, clock);

  const poll = useEffectEvent(async (signal: AbortSignal) => {
    const next = await api.devices(signal);
    const added = newDeviceIds(resource.state.data?.devices ?? [], next);
    resource.patch((view) => polled(view, next));
    if (added.length > 0) {
      dispatch({ type: "fresh", ids: added });
    }
  });
  useEffect(() => {
    if (!polling) {
      return undefined;
    }
    const controller = new AbortController();
    const timer = setInterval(() => {
      poll(controller.signal).catch(() => undefined);
    }, POLL_MS);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [polling]);

  const failed = (error: unknown) => dispatch({ type: "failed", message: toErrorView(error).message });

  const makeCode = (kind: PairKind) => {
    dispatch({ type: "busy", what: "code" });
    return api.createCode(kind).then(
      (result) => {
        resource.patch((view) => withCode(view, codeOf(result, new Date(now()))));
        dispatch({ type: "code-started" });
      },
      (error: unknown) => {
        if (error instanceof PairCodeLimited) {
          dispatch({ type: "limited", until: new Date(new Date(now()).getTime() + error.retryAfter * 1000).toISOString() });
          return;
        }
        failed(error);
      },
    );
  };

  const confirm = () => {
    const dialog = ui.dialog;
    if (!dialog) {
      return;
    }
    if (dialog.kind === "detail") {
      return;
    }
    if (dialog.kind === "revoke") {
      dispatch({ type: "busy", what: "revoke" });
      return api.revoke(dialog.id).then(() => {
        resource.patch((view) => withRevoked(view, dialog.id, now()));
        dispatch({ type: "done" });
      }, failed);
      return;
    }
    const problem = nameProblem(dialog.name);
    if (problem) {
      dispatch({ type: "failed", message: problem });
      return;
    }
    const rename = api.rename;
    if (!rename) {
      return;
    }
    dispatch({ type: "busy", what: "rename" });
    return rename(dialog.id, dialog.name.trim()).then((device) => {
      resource.patch((view) => withRenamed(view, device));
      dispatch({ type: "done" });
    }, failed);
  };

  return (
    <NowProvider now={clock}>
      <DevicesView
        state={resource.state}
        ui={ui}
        onPair={() => dispatch({ type: "choose" })}
        onMakeCode={() => makeCode(data?.code ? data.code.kind : ui.kind)}
        onKind={(kind) => dispatch({ type: "choose-kind", kind })}
        onCancelPair={() => dispatch({ type: "choose-cancel" })}
        onAskDetail={(id) => dispatch({ type: "ask-detail", id })}
        onCopyLink={() => {
          if (data?.code) {
            copy(data.code.link);
            dispatch({ type: "copied" });
          }
        }}
        onAskRevoke={(id) => dispatch({ type: "ask-revoke", id })}
        onAskRename={
          api.rename
            ? (id) => {
                const device = data?.devices.find((candidate) => candidate.id === id);
                dispatch({ type: "ask-rename", id, name: device?.name ?? "" });
              }
            : undefined
        }
        onEditName={(name) => dispatch({ type: "edit-name", name })}
        onConfirm={confirm}
        onClose={() => dispatch({ type: "close" })}
        onRetry={resource.retry}
        top={top}
      />
    </NowProvider>
  );
}
