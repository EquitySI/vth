import { run } from "../../api/cli";
import type { PairCodeResult, RemoteDevice } from "../../design/contract/devices";

// Pair a laptop (DIST-03): the main makes a one-time code of scope `operator`; the laptop opens the main's address in
// a browser, gets the sign-in page and types the code. The server then keeps the laptop's token in an HttpOnly
// cookie, so the code is the only secret a person handles and the token is never shown or copied.

/** How long a laptop code lives, in seconds: the same 5 minutes as a phone's. */
export const LAPTOP_TTL_SECONDS = 300;

/** `vth remote pair --scope operator --ttl 300` (vt.remote.pair.v2): a code a laptop's browser redeems. It ends every
 * earlier unused code, a phone's too. */
export const laptopPair = () =>
  run<PairCodeResult>(["remote", "pair", "--scope", "operator", "--ttl", LAPTOP_TTL_SECONDS]);

/** What a paired laptop may do on the main (the operator scope, decision 7 of the plan). */
export const LAPTOP_MAY =
  "Run backtests, optimizations and data downloads, control paper trading and schedules, halt an account, and read " +
  "what a phone reads.";
export const LAPTOP_MAY_NOT = "It never runs live trading, sees account keys or manages devices.";

/** The device list was read again while a laptop code was shown: the laptop that used it, if one did. */
export function pairedLaptop(added: readonly string[], devices: readonly RemoteDevice[]): RemoteDevice | undefined {
  return devices.find((device) => added.includes(device.id) && !device.revoked && (device.platform as string) === "laptop");
}
