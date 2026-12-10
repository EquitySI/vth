import type { ExportTopic } from "../../design/contract/connections";
import type { KeyForm } from "./connections";

/** Everything a person can do on Connections. The container wires each to the API; the gallery passes
 * `noActions`. */
export interface ConnectionsActions {
  onTab: (tab: "keys" | "acting" | "activity") => void;
  onRefresh: () => void;
  onRetry: () => void;
  // Making a key.
  onOpenCreate: () => void;
  onForm: (change: Partial<KeyForm>) => void;
  onToggleTopic: (topic: ExportTopic) => void;
  onSubmit: () => void;
  /** Copy a part of the new key: its id is "key", "curl" or "mcp". */
  onCopyCreated: (id: "key" | "curl" | "mcp", text: string) => void;
  onDoneCreated: () => void;
  onBackCreated: () => void;
  onCloseCreated: () => void;
  // Asking before a change.
  onAskClients: (keyId: string) => void;
  onAskRevokeKey: (keyId: string) => void;
  onAskRevokeKeys: () => void;
  onAskRevokeGrant: (grantId: string) => void;
  onAskRevokeGrants: () => void;
  onConfirm: () => void;
  onCloseDialog: () => void;
  // Proposals and the rest.
  onDeny: (proposalId: string) => void;
  onCopy: (id: string, text: string) => void;
  onDismissProblem: () => void;
  onDismissStopped: () => void;
  onMore: (list: "keys" | "history" | "log") => void;
  onLogKey: (keyId: string) => void;
}

const noop = () => undefined;

export const noActions: ConnectionsActions = {
  onTab: noop,
  onRefresh: noop,
  onRetry: noop,
  onOpenCreate: noop,
  onForm: noop,
  onToggleTopic: noop,
  onSubmit: noop,
  onCopyCreated: noop,
  onDoneCreated: noop,
  onBackCreated: noop,
  onCloseCreated: noop,
  onAskClients: noop,
  onAskRevokeKey: noop,
  onAskRevokeKeys: noop,
  onAskRevokeGrant: noop,
  onAskRevokeGrants: noop,
  onConfirm: noop,
  onCloseDialog: noop,
  onDeny: noop,
  onCopy: noop,
  onDismissProblem: noop,
  onDismissStopped: noop,
  onMore: noop,
  onLogKey: noop,
};
