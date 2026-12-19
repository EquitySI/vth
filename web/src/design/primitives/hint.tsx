import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import css from "./hint.module.css";
import { Portal } from "./menu";

// A word or a figure that can be asked what it means: a pointer over it, the keyboard focus or a tap shows the
// explanation, and Escape or a press elsewhere puts it away. A screen reader hears the explanation as the
// description of the button, shown or not.

export interface HintButtonProps {
  /** The explanation, a sentence a line: the definition, then why there is no value. */
  lines: readonly string[];
  /** What the button shows; it is the button's accessible name. */
  children?: ReactNode;
  /** The accessible name of a button that shows nothing of its own, laid over a figure. */
  label?: string | undefined;
  className?: string | undefined;
  /** A press does this as well (a column header that sorts). */
  onPress?: (() => void) | undefined;
  /** The button is an action that is off: `aria-disabled`, still focusable so the reason is reached. */
  disabled?: boolean | undefined;
  /** Data attributes for the look of the button it stands for. */
  attrs?: Readonly<Record<`data-${string}`, string | boolean | undefined>> | undefined;
}

/** How long the explanation stays after the pointer leaves, so the pointer can move onto it (WCAG 1.4.13). */
const GRACE_MS = 120;

export function HintButton({ lines, children, label, className, onPress, disabled, attrs }: HintButtonProps) {
  const id = useId();
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(false);
  const [style, setStyle] = useState<CSSProperties>({});
  const tip = useRef<HTMLDivElement>(null);
  const leaving = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const stay = useCallback(() => clearTimeout(leaving.current), []);
  const show = () => {
    stay();
    setOpen(true);
  };
  const leave = () => {
    stay();
    leaving.current = setTimeout(() => setOpen(false), GRACE_MS);
  };
  useEffect(() => stay, [stay]);

  useLayoutEffect(() => {
    if (!open || !anchor) {
      return undefined;
    }
    const place = () => {
      const box = tip.current;
      if (!box) {
        return;
      }
      const rect = anchor.getBoundingClientRect();
      const edge = 8;
      const gap = 4;
      const below = rect.bottom + gap + box.offsetHeight <= window.innerHeight - edge;
      setStyle({
        top: below ? rect.bottom + gap : Math.max(edge, rect.top - gap - box.offsetHeight),
        left: Math.max(edge, Math.min(rect.left, window.innerWidth - box.offsetWidth - edge)),
      });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, anchor]);

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!anchor?.contains(target) && !tip.current?.contains(target)) {
        setOpen(false);
      }
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", outside);
    // In the capture phase: Escape closes the explanation before the dialog around it.
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape, true);
    };
  }, [open, anchor]);

  return (
    <>
      <button
        ref={setAnchor}
        type="button"
        className={`${css.trigger} ${className ?? ""}`}
        {...attrs}
        aria-disabled={disabled || undefined}
        aria-describedby={id}
        aria-label={label}
        onFocus={show}
        onBlur={() => setOpen(false)}
        onClick={() => {
          show();
          onPress?.();
        }}
        onPointerEnter={(event) => {
          if (event.pointerType === "mouse") {
            show();
          }
        }}
        onPointerLeave={(event) => {
          if (event.pointerType === "mouse") {
            leave();
          }
        }}
      >
        {children}
      </button>
      <span id={id} hidden>
        {lines.join(". ")}
      </span>
      {open ? (
        <Portal anchor={anchor}>
          <div ref={tip} className={css.tip} style={style} role="tooltip" aria-hidden="true" onPointerEnter={stay} onPointerLeave={leave}>
            {lines.map((line) => (
              <span key={line} className={css.line}>
                {line}
              </span>
            ))}
          </div>
        </Portal>
      ) : null}
    </>
  );
}
