import { CERTIFICATE_MESSAGE } from "../../api/errors";
import type { ConnectionState } from "../../connection/machine";
import { useConnection } from "../../connection/provider";
import type { Computer } from "../../design/contract/computers";
import { own } from "../../design/i18n";
import { Notice } from "../../design/primitives";
import { useComputers } from "./computers";

// The link to the computer the app is on, in words: the banner over a page (Spec 30 section 6.6). The shell draws it on its
// pages, the root over the one page without a shell (Pair). Nothing while the computer answers.

export type Connection = "checking" | "connected" | "reconnecting" | "unreachable" | "offline";

export interface Link {
  connection: Connection;
  /** The computer showed a certificate that is not the pinned one: waiting does not help. */
  certificate?: boolean | undefined;
  onRetry: () => void;
  /** This device has no key for the computer the app is on: another one can be used, or this one paired again. */
  ended?: boolean | undefined;
  /** Another computer is paired and can be used. */
  another?: boolean | undefined;
  onPair?: (() => void) | undefined;
}

/** Without a pairing there is no link to say anything about. */
const CONNECTION: Readonly<Record<ConnectionState, Connection>> = {
  unpaired: "checking",
  checking: "checking",
  connected: "connected",
  reconnecting: "reconnecting",
  unreachable: "unreachable",
  offline: "offline",
  unauthorized: "checking",
};

export function useLink(): Link {
  const { state, error, retry, reload, computers, computer } = useConnection();
  const open = computers.find((row) => row.id === computer);
  // Its entry could not be read: the store is asked again, not the computer.
  const unread = open !== undefined && open.link === null && open.unread;
  return {
    connection: unread ? "unreachable" : CONNECTION[state],
    certificate: error === CERTIFICATE_MESSAGE,
    onRetry: () => void (unread ? reload() : retry()),
    ended: open !== undefined && open.link === null && !open.unread,
    another: computers.some((row) => row.id !== computer && row.link !== null),
  };
}

export function ConnectionNotice({ link, computer }: { link: Link; computer: Pick<Computer, "name" | "address"> | undefined }) {
  const name = computer ? own(computer.name) : "the computer";
  if (link.ended) {
    return (
      <Notice banner tone="warning" icon="phone" title={`${name} does not accept this device any more`} action={link.onPair ? { label: "Pair it again", onPress: link.onPair } : undefined}>
        {link.another ? "Pair it again, or use another computer." : "Pair it again to use it."}
      </Notice>
    );
  }
  switch (link.connection) {
    case "reconnecting":
      return <Notice banner tone="warning" icon="refresh" title={`Reconnecting to ${name}...`} />;
    case "unreachable":
      return (
        <Notice
          banner
          tone="danger"
          icon="wifiOff"
          title={link.certificate ? CERTIFICATE_MESSAGE : computer ? `Cannot reach ${name} at ${computer.address}` : `Cannot reach ${name}`}
          action={{ label: "Retry", onPress: link.onRetry }}
        />
      );
    case "offline":
      return <Notice banner tone="warning" icon="wifiOff" title="No network on this device" />;
    default:
      return null;
  }
}

/** The banner of a page without a shell: Pair. That page itself says why there is no computer to use, so the banner does not. */
export function ConnectionBanner() {
  const { state, current } = useComputers();
  const link = useLink();
  return link.ended && !link.another ? null : <ConnectionNotice link={link} computer={state.data?.find((row) => row.id === current)} />;
}
