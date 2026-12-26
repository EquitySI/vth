import { CERTIFICATE_MESSAGE } from "../../api/errors";
import type { ConnectionState } from "../../connection/machine";
import { useConnection } from "../../connection/provider";
import type { Computer } from "../../design/contract/computers";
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
  const { state, error, retry } = useConnection();
  return { connection: CONNECTION[state], certificate: error === CERTIFICATE_MESSAGE, onRetry: () => void retry() };
}

export function ConnectionNotice({ link, computer }: { link: Link; computer: Pick<Computer, "name" | "address"> | undefined }) {
  const name = computer?.name ?? "the computer";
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

/** The banner of a page without a shell. */
export function ConnectionBanner() {
  return <ConnectionNotice link={useLink()} computer={useComputers().state.data?.[0]} />;
}
