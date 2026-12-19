import { useEffect, useId, useSyncExternalStore } from "react";
import { useBusyWords } from "./busy";
import { Spinner } from "./spinner";
import { useUpdatingMark } from "./updating";
import css from "./updatingmark.module.css";

// The marks drawn now, in the order they were drawn: the first one speaks for a control that waits, so a page and the dock
// that both draw a mark say it once.
const marks: string[] = [];
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function useSpeaks(id: string): boolean {
  useEffect(() => {
    marks.push(id);
    listeners.forEach((listener) => listener());
    return () => {
      marks.splice(marks.indexOf(id), 1);
      listeners.forEach((listener) => listener());
    };
  }, [id]);
  return useSyncExternalStore(subscribe, () => marks[0] === id);
}

/** A small pill at the top while something is read again: the page keeps what it shows. It appears only after
 * 250 ms (`useUpdatingMark`), so a quick answer shows nothing. It holds the one live region of the app: what the pill
 * says and what a control that waits says ("Loading", "Saving...", "Working…", then "Still working...") are read out
 * once, politely, from here (docs/loading.md). */
export function UpdatingMark() {
  const updating = useUpdatingMark();
  const words = useBusyWords();
  const speaks = useSpeaks(useId());
  return (
    <div className={css.place} role="status">
      {updating ? (
        <span className={css.mark}>
          <Spinner size="sm" />
          <span>Updating</span>
        </span>
      ) : null}
      {words && speaks ? <span className={css.hidden}>{words}</span> : null}
    </div>
  );
}
