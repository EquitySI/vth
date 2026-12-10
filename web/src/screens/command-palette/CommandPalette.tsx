import { useReducer, useState } from "react";
import type { PaletteAction, PaletteApi } from "../../design/contract/palette";
import { CommandPaletteView } from "./CommandPaletteView";
import { HaltSheet } from "../../components/halt/HaltSheet";
import { useHaltAccounts } from "./haltAccounts";
import { entryOf, haltItems, initialPalette, paletteReducer, runOf } from "./palette";

// The container of S-34: reads the cached lists once, runs the entry the person picked (opens an address or does an
// action) and tells the page when to close. It gets the API, the recent ids and what to do as props, so it never
// imports a router or the browser's storage. A Halt item is added for each account of the shell that is not halted; it
// asks first with the one halt sheet of the app (which sends `connectors halt KEY` once and never resumes), and Back
// returns to the list.

export interface CommandPaletteProps {
  /** The cached lists and the fixed actions. */
  api: Pick<PaletteApi, "entries">;
  /** The ids used last, newest first: kept by the client in `vt-workspace`. */
  recent: readonly string[];
  /** An entry was used: it comes first next time. */
  onUse: (id: string) => void;
  /** Open this address. */
  onOpen: (address: string) => void;
  /** Do a fixed action: change the theme, show the jobs, start a new alpha. */
  onAction: (action: PaletteAction) => void;
  onClose: () => void;
}

export function CommandPalette({ api, recent, onUse, onOpen, onAction, onClose }: CommandPaletteProps) {
  const [cached] = useState(() => api.entries());
  const halting = useHaltAccounts();
  const entries = [...cached, ...haltItems(halting?.accounts ?? [])];
  const [ui, dispatch] = useReducer(paletteReducer, initialPalette);

  const run = (id: string) => {
    const entry = entryOf(entries, id);
    if (!entry) {
      return;
    }
    const todo = runOf(entry);
    if (todo.kind === "ask") {
      dispatch({ type: "ask", id });
      return;
    }
    onUse(id);
    if (todo.kind === "open") {
      onOpen(todo.address);
    } else if (todo.kind === "action") {
      onAction(todo.action);
    }
    onClose();
  };

  const asked = entryOf(entries, ui.confirming);
  if (asked?.account) {
    return (
      <HaltSheet
        account={asked.account}
        environment={halting?.accounts.find((account) => account.key === asked.account)?.environment}
        onDone={(answer) => {
          if (!answer) {
            dispatch({ type: "back" });
            return;
          }
          onUse(asked.id);
          halting?.onHalted(answer);
          onClose();
        }}
      />
    );
  }

  return (
    <CommandPaletteView
      entries={entries}
      recent={recent}
      ui={ui}
      onQuery={(value) => dispatch({ type: "query", value })}
      onSelect={(id) => dispatch({ type: "select", id })}
      onMove={(delta, ids) => dispatch({ type: "move", delta, ids })}
      onRun={run}
      onClose={onClose}
    />
  );
}
