/** The four `vth remote` commands the Devices screen uses (Spec 30 section 12.5): the gateway runs them in local mode only. */
import type { DevicesApi, PairCodeResult, RemoteDevice, RemoteStatus, RevokeResult } from "../design/contract/devices";
import { run } from "./cli";
import { viewed } from "./settings";

/** How long a pairing code lives, in seconds (Spec 30 section 12.7). */
export const PAIR_TTL_SECONDS = 300;

/** `vth remote status` (vt.remote.status.v1). */
export const remoteStatus = () => run<RemoteStatus>(["remote", "status"]);

/** `vth remote devices` (vt.remote.devices.v1): every device, newest first. */
export const remoteDevices = async (): Promise<RemoteDevice[]> => (await run<{ items: RemoteDevice[] }>(["remote", "devices"])).items;

/** `vth remote pair --ttl 300` (vt.remote.pair.v2): a new code; it ends every earlier unused one. */
export const remotePair = () => run<PairCodeResult>(["remote", "pair", "--ttl", PAIR_TTL_SECONDS]);

/** `vth remote revoke ID` (vt.remote.revoke.v1). */
export const remoteRevoke = (id: string) => run<RevokeResult>(["remote", "revoke", id]);

/** The calls of the screen's contract, over the four commands; a failure reaches the screen with the CLI's message. A
 * command cannot be cancelled, so the screen's abort signal only stops it from using the answer. */
export const devicesApi: Pick<DevicesApi, "status" | "devices" | "createCode" | "revoke"> = {
  status: () => viewed(remoteStatus, "remote status"),
  devices: () => viewed(remoteDevices, "remote devices"),
  createCode: () => viewed(remotePair, "remote pair"),
  revoke: (id) => viewed(() => remoteRevoke(id), "remote revoke"),
};
