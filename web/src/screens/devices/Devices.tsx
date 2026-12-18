import { useEffect, useEffectEvent, useReducer, useState } from "react";
import type { DevicesApi, DevicesData, PairCodeResult } from "../../design/contract/devices";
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
  polled,
  secondsLeft,
  withCode,
  withRevoked,
} from "./devices";
import { LaptopPairCard } from "./LaptopPairCard";
import { laptopPair, pairedLaptop } from "./laptop";
import { useTicker } from "./useTicker";

// S-29: Devices. Reads `remote status` and `remote devices`, makes a code, reads the device list every 2 s
// while a code is shown, and revokes a device after the question. The view draws it all.

/** The four commands of Spec 30 section 12.5: no command renames a device. */
export type DevicesCalls = Pick<DevicesApi, "status" | "devices" | "createCode" | "revoke">;

export interface DevicesProps {
  api: DevicesCalls;
  /** The clock, as an ISO time. */
  now: () => string;
  /** Put text on the clipboard: the page does it; a screen never touches the browser. */
  copy: (text: string) => void;
  /** Makes a laptop code (`remote pair --scope operator`); the real command unless a test gives another. */
  laptopCode?: () => Promise<PairCodeResult>;
}

interface LaptopState {
  code: PairCodeResult | null;
  busy: boolean;
  /** The name of the laptop that used the code. */
  paired: string | null;
}

const NO_LAPTOP: LaptopState = { code: null, busy: false, paired: null };

export function Devices({ api, now, copy, laptopCode = laptopPair }: DevicesProps) {
  const resource = useResource<DevicesData>(
    async (signal) => {
      const [status, devices] = await Promise.all([api.status(signal), api.devices(signal)]);
      return dataOf(status, devices);
    },
    { now, isEmpty: isEmptyData },
  );
  const [ui, dispatch] = useReducer(devicesUi, undefined, () => initialUi());
  const clock = useTicker(now);
  const data = resource.state.data;
  const [laptop, setLaptop] = useState<LaptopState>(NO_LAPTOP);
  const laptopWaits = laptop.code != null && secondsLeft(laptop.code, clock) > 0;
  const polling = (data?.code != null && !codeExpired(data.code, clock)) || laptopWaits;

  const poll = useEffectEvent(async (signal: AbortSignal) => {
    const next = await api.devices(signal);
    const added = newDeviceIds(resource.state.data?.devices ?? [], next);
    resource.patch((view) => polled(view, next));
    if (added.length > 0) {
      dispatch({ type: "fresh", ids: added });
    }
    const joined = laptop.code ? pairedLaptop(added, next) : undefined;
    if (joined) {
      setLaptop({ code: null, busy: false, paired: joined.name });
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

  const makeCode = () => {
    setLaptop(NO_LAPTOP); // a new code ends the laptop's unused one
    dispatch({ type: "busy", what: "code" });
    api.createCode().then((result) => {
      resource.patch((view) => withCode(view, codeOf(result, new Date(now()))));
      dispatch({ type: "code-started" });
    }, failed);
  };

  const makeLaptopCode = () => {
    setLaptop({ ...NO_LAPTOP, busy: true });
    laptopCode().then(
      (code) => {
        resource.patch((view) => ({ ...view, code: null })); // the phone's unused code ended too
        setLaptop({ code, busy: false, paired: null });
      },
      (error: unknown) => {
        setLaptop(NO_LAPTOP);
        failed(error);
      },
    );
  };

  const confirm = () => {
    const dialog = ui.dialog;
    if (!dialog) {
      return;
    }
    dispatch({ type: "busy", what: "revoke" });
    api.revoke(dialog.id).then(() => {
      resource.patch((view) => withRevoked(view, dialog.id, now()));
      dispatch({ type: "done" });
    }, failed);
  };

  return (
    <NowProvider now={clock}>
      <DevicesView
        state={resource.state}
        ui={ui}
        onPair={makeCode}
        onCopyLink={() => {
          if (data?.code) {
            copy(data.code.link);
            dispatch({ type: "copied" });
          }
        }}
        onAskRevoke={(id) => dispatch({ type: "ask-revoke", id })}
        onConfirm={confirm}
        onClose={() => dispatch({ type: "close" })}
        onRetry={resource.retry}
        laptop={
          <LaptopPairCard
            code={laptop.code}
            busy={laptop.busy}
            paired={laptop.paired}
            onPair={makeLaptopCode}
            onDone={() => setLaptop(NO_LAPTOP)}
          />
        }
      />
    </NowProvider>
  );
}
