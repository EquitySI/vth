import { useEffect, useState } from "react";
import { NOT_PAIRED, desktopRemote, devicesApi, type DesktopRemote } from "../api/devices";
import { isDesktop } from "../api/desktop";
import { Notice, Screen, Stack, UpdatingMark, useOnRemote } from "../design/primitives";
import { DesktopRemoteCard } from "../screens/devices/DesktopRemote";
import { Devices as DevicesScreen } from "../screens/devices/Devices";
import { ONLY_AT_MAIN } from "../screens/devices/devices";
import { copyText } from "../screens/workers/clipboard";

const now = () => new Date().toISOString();

/** Devices (S-29, Spec 30 section 12.7): the remote server, a short link and a typed code to pair a laptop, a phone or
 * the desktop app, and the paired devices with Revoke. It reads `remote status` and `remote devices`, and runs `remote
 * pair` and `remote revoke`. In the desktop app it starts with this app's own pairing with a main (DIST-07); paired,
 * the app is a remote of that main, whose devices are managed at its own console. A laptop's browser is told the same: the
 * main refuses `remote devices` from a remote, so nothing is asked. */
export function Devices() {
  const desktop = isDesktop();
  const onRemote = useOnRemote();
  const [remote, setRemote] = useState<DesktopRemote | null>(null);
  useEffect(() => {
    if (desktop) {
      desktopRemote.status().then(setRemote, () => setRemote(NOT_PAIRED));
    }
  }, [desktop]);
  // Paired or unpaired, every command now goes elsewhere: the app starts again on its new side.
  const card = remote ? <DesktopRemoteCard api={desktopRemote} state={remote} onChanged={() => window.location.reload()} /> : null;
  if (desktop && remote === null) {
    // The app's pairing decides where the commands go: nothing is read before it is known.
    return <Screen title="Devices">{null}</Screen>;
  }
  if (remote?.paired) {
    return (
      <Screen title="Devices" subtitle={`This app is a remote of ${remote.main_name ?? "a main"}`}>
        <Stack gap={4}>
          {card}
          <Notice tone="info" title="Devices are managed at the main's own console">
            {`Pairing and revoking laptops, phones and desktop apps is done at ${remote.main_name ?? "the main"} itself, never from a remote.`}
          </Notice>
        </Stack>
      </Screen>
    );
  }
  if (!desktop && onRemote) {
    return (
      <Screen title="Devices" subtitle="Seen from a remote">
        <Notice tone="info" icon="lock" title={ONLY_AT_MAIN}>
          Pairing, renaming and revoking devices is done in the main's web UI on the main itself, never from a remote. The main does not send its list of devices to a remote either.
        </Notice>
      </Screen>
    );
  }
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <DevicesScreen api={devicesApi} now={now} copy={copyText} top={card} />
    </>
  );
}
