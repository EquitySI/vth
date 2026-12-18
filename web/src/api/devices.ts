/** The four `vth remote` commands the Devices screen uses (Spec 30 section 12.5): the gateway runs them in local mode only. */
import type { DevicesApi, PairCodeResult, PairKind, RemoteDevice, RemoteStatus, RevokeResult } from "../design/contract/devices";
import { run } from "./cli";
import { isDesktop } from "./desktop";
import { viewed } from "./settings";

/** How long a pairing code lives, in seconds (Spec 30 section 12.7). */
export const PAIR_TTL_SECONDS = 300;

/** `vth remote status` (vt.remote.status.v1). */
export const remoteStatus = () => run<RemoteStatus>(["remote", "status"]);

/** `vth remote devices` (vt.remote.devices.v1): every device, newest first. */
export const remoteDevices = async (): Promise<RemoteDevice[]> => (await run<{ items: RemoteDevice[] }>(["remote", "devices"])).items;

/** `vth remote pair --ttl 300` (vt.remote.pair.v2): a new code; it ends every earlier unused one. A laptop's browser
 * and the desktop app get a code of the scope `operator` (`--scope operator`); a phone one of the scope `mobile`. */
export const remotePair = async (kind: PairKind = "phone"): Promise<PairCodeResult> => {
  const scope = kind === "phone" ? [] : ["--scope", "operator"];
  const result = await run<PairCodeResult>(["remote", "pair", "--ttl", PAIR_TTL_SECONDS, ...scope]);
  return { ...result, kind, scope: kind === "phone" ? "mobile" : "operator" };
};

/** `vth remote revoke ID` (vt.remote.revoke.v1). */
export const remoteRevoke = (id: string) => run<RevokeResult>(["remote", "revoke", id]);

/** The calls of the screen's contract, over the four commands; a failure reaches the screen with the CLI's message. A
 * command cannot be cancelled, so the screen's abort signal only stops it from using the answer. */
export const devicesApi: Pick<DevicesApi, "status" | "devices" | "createCode" | "revoke"> = {
  status: () => viewed(remoteStatus, "remote status"),
  devices: () => viewed(remoteDevices, "remote devices"),
  createCode: (kind) => viewed(() => remotePair(kind), "remote pair"),
  revoke: (id) => viewed(() => remoteRevoke(id), "remote revoke"),
};

// -- this desktop app as a remote of a main (DIST-07) --------------------------------------------------------------
//
// The desktop app never hosts a main in version 1: it runs `vth` on this computer, or, once paired with a main, sends
// every command to that main as a device of the platform `desktop` and the scope `operator`. The pairing takes the
// main's address, its certificate fingerprint and a code made at the main's own console (`vth remote pair --scope
// operator`). The app keeps the main's token in its own config folder: no call here ever returns it.

/** What the app says of its pairing: the main it is a remote of, never the token. */
export interface DesktopRemote {
  paired: boolean;
  url: string | null;
  fingerprint: string | null;
  device_id: string | null;
  scope: string | null;
  main_name: string | null;
  main_version: string | null;
  /** Unix seconds. */
  paired_at: number | null;
}

export interface DesktopPairRequest {
  /** `https://HOST:PORT` as the main's console shows it; `host:port` is taken as https. */
  address: string;
  /** The 64 hex digits of the main's certificate, with or without colons. */
  fingerprint: string;
  /** The code shown ABCD-EFGH. */
  code: string;
  /** What the main lists this computer as. */
  deviceName: string;
}

export const NOT_PAIRED: DesktopRemote = {
  paired: false,
  url: null,
  fingerprint: null,
  device_id: null,
  scope: null,
  main_name: null,
  main_version: null,
  paired_at: null,
};

async function invokeApp<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<T>(command, args);
}

/** The desktop app's pairing calls; in a browser the app is not there and nothing is paired. */
export const desktopRemote = {
  async status(): Promise<DesktopRemote> {
    return isDesktop() ? invokeApp<DesktopRemote>("remote_status") : NOT_PAIRED;
  },
  pair(request: DesktopPairRequest): Promise<DesktopRemote> {
    return invokeApp<DesktopRemote>("remote_pair", {
      address: request.address,
      fingerprint: request.fingerprint,
      code: request.code,
      deviceName: request.deviceName,
    });
  },
  unpair(): Promise<{ unpaired: boolean; main_confirmed: boolean | null }> {
    return invokeApp("remote_unpair");
  },
};
