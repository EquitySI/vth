import { devicesApi } from "../api/devices";
import { UpdatingMark } from "../design/primitives";
import { Devices as DevicesScreen } from "../screens/devices/Devices";

const now = () => new Date().toISOString();

/** Puts `text` on the system clipboard. A page served without TLS from another machine has no clipboard API, so the
 * old way is the fallback. */
function copyText(text: string): void {
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).catch(() => undefined);
    return;
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  document.execCommand("copy");
  area.remove();
}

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
