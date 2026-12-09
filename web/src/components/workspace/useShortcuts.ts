import { useEffect, useEffectEvent } from "react";

// The keys of the workspace (Spec 16 section 14.8): Ctrl or Cmd with K, J, B and, with Shift, D. A key is matched on
// the physical key (`KeyboardEvent.code`), so the macOS Option keys work. None fires while the focus is in the code
// editor; the others do not fire in a text field or the dock's composer either.

export interface Shortcuts {
  palette: () => void;
  jobs: () => void;
  sidebar: () => void;
  dock: () => void;
}

/** Whether the focus is in the code editor, which keeps its own Ctrl+K chords. */
export const inEditor = (target: EventTarget | null): boolean => target instanceof Element && target.closest(".monaco-editor") !== null;

/** Whether the focus is somewhere that types: a field, an editor, the dock's composer. */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) {
    return false;
  }
  if (target.closest(".monaco-editor") !== null) {
    return true;
  }
  const field = target.closest("input, textarea, select, [contenteditable]");
  return field !== null && field.getAttribute("contenteditable") !== "false";
}

export type ShortcutName = keyof Shortcuts;

/** The workspace action a key press asks for, or null. */
export function shortcutOf(event: Pick<KeyboardEvent, "code" | "ctrlKey" | "metaKey" | "shiftKey" | "altKey">): ShortcutName | null {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) {
    return null;
  }
  if (event.shiftKey) {
    return event.code === "KeyD" ? "dock" : null;
  }
  return event.code === "KeyK" ? "palette" : event.code === "KeyJ" ? "jobs" : event.code === "KeyB" ? "sidebar" : null;
}

export function useShortcuts(actions: Shortcuts): void {
  const act = useEffectEvent((name: ShortcutName) => actions[name]());
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const name = shortcutOf(event);
      // The palette opens from a field too, as in the design; the editor keeps its chords.
      if (name === null || (name === "palette" ? inEditor(event.target) : isTyping(event.target))) {
        return;
      }
      event.preventDefault();
      act(name);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
