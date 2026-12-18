import { useReducer, useRef, useState, type ReactNode } from "react";
import type { ConnectionsApi, ConnectionsView as ConnectionsData, KeyUse } from "../../design/contract/connections";
import { useTicker } from "../devices/useTicker";
import { useAddressSync } from "../shared/addressSync";
import { NowProvider } from "../shared/clock";
import { toErrorView, useResource } from "../shared/resource";
import type { ConnectionsActions } from "./ConnectionsActions";
import { ConnectionsView } from "./ConnectionsView";
import {
  POLL_MS,
  arrivals,
  connectionsAddressOf,
  connectionsTabOf,
  connectionsUi,
  formProblems,
  hasProblems,
  initialConnectionsUi,
  isEmptyConnections,
  newKeyOf,
  takenNames,
  type ConnectionsUi,
} from "./connections";

// S-28: Connections. Reads the keys, the grants, the proposals and the log, and reads them again every 10 s
// while the page is open so a proposal shows while it can still be decided. Each change asks first (the view
// draws the question), then calls its command and says the result: the new key once, a revoke, the kill switch.

export interface ConnectionsProps {
  api: ConnectionsApi;
  /** The mock clock, as an ISO time. */
  now: () => string;
  /** Put text on the clipboard. The app does it; a screen never touches the browser. */
  copy: (text: string) => void;
  /** Read again this often (ms); 0 leaves the page as it was loaded. */
  pollMs?: number | undefined;
  /** The tab the address asks for; a change made here is written back through `navigate`. */
  tab?: ConnectionsUi["tab"] | undefined;
  navigate?: ((address: string) => void) | undefined;
  /** The switch to the other part of /live/connectors, drawn in the page's actions. */
  switcher?: ReactNode;
}

export function Connections({ api, now, copy, pollMs = POLL_MS, tab, navigate, switcher }: ConnectionsProps) {
  const [ui, dispatch] = useReducer(connectionsUi, undefined, () => ({ ...initialConnectionsUi, ...(tab ? { tab } : {}) }));
  useAddressSync(
    connectionsAddressOf(ui.tab),
    tab ? connectionsAddressOf(tab) : undefined,
    navigate ?? (() => undefined),
    (address) => dispatch({ type: "tab", tab: connectionsTabOf(new URLSearchParams(address.split("?")[1])) }),
  );
  const seen = useRef<ConnectionsData | null>(null);
  const resource = useResource<ConnectionsData>(
    async (signal) => {
      const view = await api.load(signal);
      if (!signal.aborted) {
        const added = arrivals(seen.current, view);
        seen.current = view;
        dispatch({ type: "polled", ids: added });
      }
      return view;
    },
    { now, isEmpty: isEmptyConnections, ...(pollMs > 0 ? { refreshMs: pollMs } : {}) },
  );
  const clock = useTicker(now);
  const data = resource.state.data;
  // The clients of a key are read when its dialog opens (`export keys show`); a read again of the list keeps them.
  const [clients, setClients] = useState<Readonly<Record<string, KeyUse[]>>>({});
  const shown = data ? { ...data, keys: data.keys.map((key) => (clients[key.id] ? { ...key, uses: clients[key.id] ?? null } : key)) } : null;
  // A second press while a create is on its way is ignored here, before the next render: one press, one key.
  const creating = useRef(false);

  const failed = (error: unknown) => dispatch({ type: "failed", message: toErrorView(error).message });

  const create = () => {
    const form = ui.dialog?.kind === "create" ? ui.dialog.form : null;
    if (!data || !form) {
      return;
    }
    if (creating.current) {
      return;
    }
    dispatch({ type: "submit", taken: takenNames(data.keys) });
    if (hasProblems(formProblems({ ...form, tried: true }, takenNames(data.keys)))) {
      return;
    }
    creating.current = true;
    api.createKey(newKeyOf(form)).then(
      (key) => {
        creating.current = false;
        dispatch({ type: "created", key });
        resource.refresh();
      },
      (error: unknown) => {
        creating.current = false;
        dispatch({ type: "create-failed", message: toErrorView(error).message });
      },
    );
  };

  const confirm = () => {
    const dialog = ui.dialog;
    if (!dialog || dialog.kind === "create" || dialog.kind === "clients") {
      return;
    }
    dispatch({ type: "confirm" });
    const done = () => {
      dispatch({ type: "revoked" });
      resource.refresh();
    };
    if (dialog.kind === "revoke-key") {
      api.revokeKey(dialog.id).then(done, failed);
    } else if (dialog.kind === "revoke-keys") {
      api.revokeAllKeys().then(done, failed);
    } else {
      const call = dialog.kind === "revoke-grant" ? api.revokeGrant(dialog.id) : api.revokeAllGrants();
      call.then((result) => {
        if (dialog.kind === "revoke-grant" && result.revoked.length === 0) {
          // Nothing was revoked: say so, never "stopped".
          dispatch({ type: "failed", message: "No grant was revoked. It may have ended already." });
          resource.refresh();
          return;
        }
        dispatch({ type: "stopped", result });
        resource.refresh();
      }, failed);
    }
  };

  const actions: ConnectionsActions = {
    onTab: (tab) => dispatch({ type: "tab", tab }),
    onRefresh: resource.refresh,
    onRetry: resource.retry,
    onOpenCreate: () => dispatch({ type: "open-create" }),
    onForm: (change) => dispatch({ type: "form", change }),
    onToggleTopic: (topic) => dispatch({ type: "toggle-topic", topic }),
    onSubmit: create,
    onCopyCreated: (id, text) => {
      copy(text);
      dispatch({ type: "copy-created", id });
    },
    onDoneCreated: () => dispatch({ type: "done-created" }),
    onBackCreated: () => dispatch({ type: "back-created" }),
    onCloseCreated: () => dispatch({ type: "close-created" }),
    onAskClients: (id) => {
      dispatch({ type: "ask", dialog: { kind: "clients", id, failed: null } });
      api.clients(id).then(
        (uses) => setClients((known) => ({ ...known, [id]: uses })),
        (error: unknown) => dispatch({ type: "clients-failed", id, message: toErrorView(error).message }),
      );
    },
    onAskRevokeKey: (id) => dispatch({ type: "ask", dialog: { kind: "revoke-key", id, busy: false } }),
    onAskRevokeKeys: () => dispatch({ type: "ask", dialog: { kind: "revoke-keys", busy: false } }),
    onAskRevokeGrant: (id) => dispatch({ type: "ask", dialog: { kind: "revoke-grant", id, busy: false } }),
    onAskRevokeGrants: () => dispatch({ type: "ask", dialog: { kind: "revoke-grants", busy: false } }),
    onConfirm: confirm,
    onCloseDialog: () => dispatch({ type: "close-dialog" }),
    onDeny: (id) => {
      dispatch({ type: "deny", id });
      api.denyProposal(id).then(
        (proposal) => {
          resource.patch((view) => ({
            ...view,
            proposals: view.proposals.map((item) => (item.id === proposal.id ? proposal : item)),
          }));
          dispatch({ type: "denied", id });
        },
        (error: unknown) => dispatch({ type: "deny-failed", id, message: toErrorView(error).message }),
      );
    },
    onCopy: (id, text) => {
      copy(text);
      dispatch({ type: "copied", id });
    },
    onDismissProblem: () => dispatch({ type: "dismiss-problem" }),
    onDismissStopped: () => dispatch({ type: "dismiss-stopped" }),
    onMore: (list) => dispatch({ type: "more", list }),
    onLogKey: (id) => dispatch({ type: "log-key", id }),
  };

  return (
    <NowProvider now={clock}>
      <ConnectionsView state={{ ...resource.state, data: shown }} ui={ui} actions={actions} switcher={switcher} />
    </NowProvider>
  );
}
