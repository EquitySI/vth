import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import type { LiveApi } from "../../api/live";
import type { ErrorView } from "../../design/contract/common";
import type { LiveAccount } from "../../design/contract/overview";
import { IDLE_HALT, haltReducer, isHaltOpen, type HaltModel } from "./haltModel";
import { useT } from "../../design/i18n";
import { Notice } from "../../design/primitives";
import { InFrontContext } from "../../design/primitives/window";
import { HaltSheet, haltFailedTitle } from "./HaltSheet";
import { errorText } from "../shared/refresh";
import { toErrorView } from "../shared/resource";

// The one halt of the app (Spec 16 section 18.19, D-111): the Feed, Live and the account open the same sheet, and the sheet
// sends `connectors halt` once for each confirmation. A press while the call is on its way sends nothing, and a halt
// that fails leaves the account as it was and shows the CLI's message. A halt goes to the computer its question was opened on,
// also when the app is on another one by then: two computers can hold an account with the same key. When the page is gone
// before a halt fails, because the app turned to another computer or the pairing ended, or another page is over it, the page
// that is open says it.

export interface HaltControls {
  model: HaltModel;
  ask: (key: string) => void;
  cancel: () => void;
  confirm: () => void;
  /** The accounts halted from this device since the screen opened: their rows say Halted before the next read. */
  halted: ReadonlySet<string>;
  /** The account halted last from here, until its notice is dismissed. */
  last: string | null;
  dismiss: () => void;
  /** The sheet, while it is asking, sending or showing a failure; the account is the row it is about. */
  sheet: (account: LiveAccount | null) => ReactNode;
}

export interface HaltOptions {
  onHalted?: ((key: string, at: string | null) => void) | undefined;
  /** Where the account is, when more than one computer is paired: the question names it. */
  computer?: string | undefined;
}

/** The name of the computer a page belongs to, also when only one is paired; `PerComputer` gives it to its pages. */
export const ComputerOfPage = createContext("the computer");

/** A halt that failed, with the page that sent it gone or under another one before the person closed the sheet that says so. */
interface LostHalt {
  key: string;
  computer: string;
  error: ErrorView;
}

let lost: readonly LostHalt[] = [];
const watchers = new Set<() => void>();
const watchLost = (watcher: () => void) => {
  watchers.add(watcher);
  return () => void watchers.delete(watcher);
};
const lose = (one: LostHalt) => setLost([...othersThan(one), one]);
const othersThan = (one: Pick<LostHalt, "key" | "computer">) => lost.filter((row) => row.key !== one.key || row.computer !== one.computer);
const setLost = (next: readonly LostHalt[]) => {
  lost = next;
  watchers.forEach((watcher) => watcher());
};

const NONE: ReadonlySet<string> = new Set();

export function useHalt(api: Pick<LiveApi, "halt"> | null, { onHalted, computer }: HaltOptions = {}): HaltControls {
  const [model, dispatch] = useReducer(haltReducer, IDLE_HALT);
  // What was halted, with the computer it was halted on: the same key on another one says nothing.
  const [done, setDone] = useState<{ api: typeof api; halted: ReadonlySet<string>; last: string | null }>({ api, halted: NONE, last: null });
  // Two presses can come before the first one has drawn "Halting...": the ref is what makes the second send nothing.
  const sending = useRef(false);
  const name = useContext(ComputerOfPage);
  /** The computer the open question is about. */
  const asked = useRef({ api, name });
  const inFront = useContext(InFrontContext);
  /** The page is not there any more, or under another one: nobody sees its sheet. */
  const gone = useRef(false);
  /** The failure the open sheet says. */
  const unread = useRef<LostHalt | null>(null);
  useEffect(() => {
    gone.current = !inFront;
    return () => {
      gone.current = true;
      if (unread.current) {
        lose(unread.current);
        unread.current = null;
      }
      // A question that is still open ends with it: nothing is sent, and it does not wait for the way back.
      dispatch({ type: "cancel" });
    };
  }, [inFront]);
  /** Who is told of a halt when its answer comes: the page as it is then. */
  const page = useRef({ api, onHalted });
  useEffect(() => {
    page.current = { api, onHalted };
  }, [api, onHalted]);

  const confirm = useCallback(() => {
    if (sending.current || !model.key || (model.phase !== "asking" && model.phase !== "failed")) {
      return;
    }
    const { key } = model;
    const { api: target, name: place } = asked.current;
    if (target === null) {
      // No PC is paired: nothing can be sent, and the sheet says so.
      dispatch({ type: "send" });
      dispatch({ type: "failed", error: { code: "NOT_PAIRED", message: "Not paired with a PC.", problems: [], retryable: false, command: null } });
      return;
    }
    sending.current = true;
    unread.current = null;
    dispatch({ type: "send" });
    target.halt(key).then(
      (answer) => {
        sending.current = false;
        setLost(othersThan({ key, computer: place }));
        setDone((earlier) => ({ api: target, halted: new Set(earlier.api === target ? earlier.halted : []).add(key), last: key }));
        if (page.current.api === target) {
          page.current.onHalted?.(key, answer.updated_at);
        }
        dispatch({ type: "done" });
      },
      (error: unknown) => {
        sending.current = false;
        const failure = { key, computer: place, error: toErrorView(error) };
        dispatch({ type: "failed", error: failure.error });
        if (gone.current) {
          lose(failure);
          dispatch({ type: "cancel" });
        } else {
          unread.current = failure;
        }
      },
    );
  }, [model]);

  const ask = useCallback(
    (key: string) => {
      if (!sending.current) {
        asked.current = { api, name };
        unread.current = null;
      }
      dispatch({ type: "ask", key, computer });
    },
    [api, name, computer],
  );
  const cancel = useCallback(() => {
    unread.current = null;
    dispatch({ type: "cancel" });
  }, []);
  const dismiss = useCallback(() => setDone((earlier) => ({ ...earlier, last: null })), []);
  const halted = done.api === api ? done.halted : NONE;
  const last = done.api === api ? done.last : null;

  return useMemo(
    () => ({
      model,
      ask,
      cancel,
      confirm,
      halted,
      last,
      dismiss,
      sheet: (account) => (isHaltOpen(model) ? <HaltSheet model={model} account={account} computer={model.computer} onCancel={cancel} onConfirm={confirm} /> : null),
    }),
    [model, ask, cancel, confirm, halted, last, dismiss],
  );
}

/** Where an account is resumed: never from a phone or a tablet. */
export const RESUME = "Resume in the account, on the PC";

/** The line that says which account was halted from here. */
export function HaltedNotice({ halt }: { halt: Pick<HaltControls, "last" | "dismiss"> }) {
  return halt.last === null ? null : (
    <Notice tone="warning" title={`${halt.last} is halted`} action={{ label: "Dismiss", onPress: halt.dismiss }}>
      {`New orders on it are refused. Its open orders stay on the book. ${RESUME}.`}
    </Notice>
  );
}

/** The halts whose failure outlived their page, on whatever page is open, until the person has read them. It offers no
 * second halt: the page can be the one of another computer. */
export function LostHalts() {
  const rows = useSyncExternalStore(watchLost, () => lost);
  const t = useT();
  return rows.map((row) => {
    const { key, computer, error } = row;
    return (
      <Notice
        key={`${key} ${computer}`}
        banner
        tone="danger"
        icon="halt"
        title={haltFailedTitle(`${key} on ${computer}`, error.code)}
        action={{ label: "Dismiss", onPress: () => setLost(othersThan(row)) }}
      >
        {t("{} {}", errorText(error), `It may still be trading. The app sends no second halt: check the account on ${computer}.`)}
      </Notice>
    );
  });
}
