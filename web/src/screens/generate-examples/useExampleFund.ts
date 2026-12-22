import { useReducer, useRef } from "react";
import type { ErrorView, ScreenState } from "../../design/contract/common";
import type { ExampleFund, ExampleFundApi, ExampleStatus } from "../../design/contract/settings";
import { toErrorView, useResource } from "../shared/resource";
import { applyEvent, isRunning, startedStatus } from "./fund";

// The example fund as a container runs it: `examples status` and `examples list` load what is drawn, and a setup or an
// undo streams its 15 steps into it. The job is the server's: a page that opens or reloads while one runs follows it by
// reading the status again until it ends, and never starts a second one.

export interface FundData {
  status: ExampleStatus;
  fund: ExampleFund;
}

export interface FundUi {
  dialog: "setup" | "undo" | null;
  /** The job this page started last. */
  started: "setup" | "undo" | null;
  /** A job runs that this page does not stream: the status is read again until it ends. */
  following: boolean;
  /** Why the setup or the undo of this page did not start or did not finish. */
  refused: ErrorView | null;
  /** The account whose command was copied last. */
  copied: string | null;
}

export const initialFundUi: FundUi = { dialog: null, started: null, following: false, refused: null, copied: null };

type FundAction =
  | { type: "loaded"; following: boolean }
  | { type: "ask"; dialog: FundUi["dialog"] }
  | { type: "start"; kind: "setup" | "undo" }
  | { type: "refused"; error: ErrorView }
  | { type: "dismiss" }
  | { type: "copied"; account: string };

/** The stream broke while the job may go on: the status says what became of it, so nothing is refused. */
const LOST_STREAM = "NETWORK";

function fundUi(ui: FundUi, action: FundAction): FundUi {
  switch (action.type) {
    case "loaded":
      return { ...ui, following: action.following };
    case "ask":
      return { ...ui, dialog: action.dialog, refused: null };
    case "start":
      return { ...ui, dialog: null, refused: null, following: false, started: action.kind };
    case "refused":
      // Another command holds the home: the job that shows from now on is not this page's.
      return {
        ...ui,
        refused: action.error.code === LOST_STREAM ? null : action.error,
        started: action.error.code === "EXAMPLES_BUSY" ? null : ui.started,
      };
    case "dismiss":
      return { ...ui, refused: null };
    case "copied":
      return { ...ui, copied: action.account };
  }
}

export interface ExampleFundActions {
  onAsk: (dialog: "setup" | "undo") => void;
  onCloseDialog: () => void;
  onSetup: () => void;
  onUndo: () => void;
  onRetry: () => void;
  onDismiss: () => void;
  onCopy: (account: string, command: string) => void;
  /** Open an address: a run, the job. */
  onOpen: (address: string) => void;
}

export interface ExampleFundOptions {
  api: ExampleFundApi;
  now: () => string;
  copy: (text: string) => void;
  onOpen: (address: string) => void;
  /** A job ended: the other pages read again what it made or removed. */
  onEnded: (status: ExampleStatus) => void;
}

const FOLLOW_MS = 2_000;

export interface ExampleFundFlow {
  state: ScreenState<FundData>;
  ui: FundUi;
  actions: ExampleFundActions;
}

export function useExampleFund({ api, now, copy, onOpen, onEnded }: ExampleFundOptions): ExampleFundFlow {
  const [ui, dispatch] = useReducer(fundUi, initialFundUi);
  const streaming = useRef(false);
  const resource = useResource<FundData>(
    async (signal) => {
      const [status, fund] = await Promise.all([api.status(), api.list()]);
      if (!signal.aborted) {
        const runs = isRunning(status) || status.busy;
        dispatch({ type: "loaded", following: runs && !streaming.current });
        if (ui.following && !runs) {
          onEnded(status);
        }
      }
      return { status, fund };
    },
    { now, ...(ui.following ? { refreshMs: FOLLOW_MS } : {}) },
  );
  const { patch, refresh } = resource;

  const run = (kind: "setup" | "undo") => {
    if (streaming.current) {
      return;
    }
    streaming.current = true;
    dispatch({ type: "start", kind });
    patch((data) => ({ ...data, status: startedStatus(data.status, data.fund, kind, now()) }));
    api[kind]((event) => patch((data) => ({ ...data, status: applyEvent(data.status, event) })))
      .then(
        (status) => {
          patch((data) => ({ ...data, status }));
          onEnded(status);
        },
        (error: unknown) => dispatch({ type: "refused", error: toErrorView(error) }),
      )
      .finally(() => {
        streaming.current = false;
        // The accounts' commands depend on which of them are there now; after a refusal the status is another job's.
        refresh();
      });
  };

  return {
    state: resource.state,
    ui,
    actions: {
      onAsk: (dialog) => dispatch({ type: "ask", dialog }),
      onCloseDialog: () => dispatch({ type: "ask", dialog: null }),
      onSetup: () => run("setup"),
      onUndo: () => run("undo"),
      onRetry: resource.retry,
      onDismiss: () => dispatch({ type: "dismiss" }),
      onCopy: (account, command) => {
        copy(command);
        dispatch({ type: "copied", account });
      },
      onOpen,
    },
  };
}
