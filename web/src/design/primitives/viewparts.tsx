import { useEffect, useRef, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Button } from "./controls";
import { Icon } from "./icons";
import css from "./viewparts.module.css";
import { Spinner } from "./spinner";

// The parts of a worker plugin's view that no other primitive is (PLG-49). The host draws what a plugin sends; none of it is the
// host's own words, so it must never reach the translator: `Verbatim` is the root of a view.

/** What a plugin sent: everything inside is left as it is, whatever the language (it is data, not a catalog string). The host's own
 * words inside it are translated by the part that writes them (`useT`). */
export function Verbatim({ children }: { children: ReactNode }) {
  return (
    <div className={css.verbatim} translate="no">
      {children}
    </div>
  );
}

export interface ScrollBoxProps {
  /** What it is, for a screen reader: the region takes the focus so a keyboard can scroll it. */
  label: string;
  /** In px. */
  height?: number | undefined;
  children: ReactNode;
}

/** A region that scrolls inside itself, both ways: a tree too big for the page keeps its own scroll. */
// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export function ScrollBox({ label, height, children }: ScrollBoxProps) {
  return (
    <div className={css.scroll} role="region" aria-label={label} {...scrollable} style={height ? { maxHeight: height } : undefined}>
      {children}
    </div>
  );
}

export interface ControlStatusProps {
  /** `pending`: the press was sent and the plugin has not answered; `noanswer`: it did not answer within 3 s. */
  state: "pending" | "noanswer";
  /** Press again: only with `noanswer`. */
  onRetry?: (() => void) | undefined;
  /** What the control is, so Retry says what it retries. */
  context: string;
}

/** The line after a control that was pressed: a spinner and "Sending", or "No answer" and Retry. */
export function ControlStatus({ state, onRetry, context }: ControlStatusProps) {
  const t = useT();
  return (
    <span className={css.status} data-state={state} role="status">
      {state === "pending" ? (
        <>
          <Spinner />
          <span>{t("Sending")}</span>
        </>
      ) : (
        <>
          <Icon name="alert" size={14} />
          <span>{t("No answer")}</span>
          {onRetry ? <Button size="sm" variant="ghost" label={t("Retry")} context={context} onPress={onRetry} /> : null}
        </>
      )}
    </span>
  );
}

/** Takes the focus to the first control inside it when it opens: the gallery draws the focus ring of a control with it. */
export function FocusFirst({ active, children }: { active: boolean; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (active) {
      box.current?.querySelector<HTMLElement>("button:not(:disabled), [role=switch]:not(:disabled)")?.focus();
    }
  }, [active]);
  return (
    <div ref={box} className={css.verbatim}>
      {children}
    </div>
  );
}
