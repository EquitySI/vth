import { devicesApi } from "../api/devices";
import { UpdatingMark } from "../design/primitives";
import { Devices as DevicesScreen } from "../screens/devices/Devices";
import { copyText } from "../screens/workers/clipboard";

const now = () => new Date().toISOString();

/** Devices (S-29, Spec 30 section 12.7): the remote server, a short link and a typed code to pair a phone, and the
 * paired devices with Revoke. It reads `remote status` and `remote devices`, and runs `remote pair` and `remote revoke`. */
export function Devices() {
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <DevicesScreen api={devicesApi} now={now} copy={copyText} />
    </>
  );
}
