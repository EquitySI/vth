import type { ReactNode } from "react";
import css from "./text.module.css";

export type Tone = "default" | "muted" | "faint" | "success" | "warning" | "danger" | "info" | "accent";
export type TextSize = "xs" | "sm" | "md" | "lg" | "xl" | "xxl";

export interface TextProps {
  children: ReactNode;
  /** `number` uses tabular figures and never wraps; `mono` is for ids, addresses and code. */
  variant?: "body" | "small" | "number" | "mono" | undefined;
  tone?: Tone | undefined;
  size?: TextSize | undefined;
  weight?: "regular" | "medium" | "bold" | undefined;
  /** Cut the text after this many lines. */
  lines?: number | undefined;
  /** Read the text out when it changes, politely: a count or a status that updates live. */
  announce?: boolean | undefined;
  align?: "start" | "end" | "center" | undefined;
  /** Keep the text on one line (a short id or a kind); it never wraps. */
  nowrap?: boolean | undefined;
  /** One line no wider than a table column, the rest behind an ellipsis: a long message in a dense row. The
   * whole text is still read out, and shows on hover. */
  truncate?: boolean | undefined;
  /** The text is somebody's own (an id, a symbol, a tag, a file name), never ours: it is not translated. */
  verbatim?: boolean | undefined;
}

/** All text is inside Text or Heading, as React Native requires. The direction follows the text, so a
 * right-to-left name keeps its order inside a left-to-right line. */
export function Text(props: TextProps) {
  const { children, variant = "body", tone = "default", size, weight, lines, align, nowrap } = props;
  return (
    <span
      dir="auto"
      translate={props.verbatim ? "no" : undefined}
      role={props.announce ? "status" : undefined}
      className={css.text}
      data-variant={variant}
      data-tone={tone}
      data-weight={weight}
      data-size={size}
      data-align={align}
      data-nowrap={nowrap || undefined}
      data-lines={lines}
      data-truncate={props.truncate || undefined}
      title={props.truncate && typeof children === "string" ? children : undefined}
      style={lines ? { WebkitLineClamp: lines } : undefined}
    >
      {children}
    </span>
  );
}

/** A section title. The screen title (level 1) belongs to Screen. */
export function Heading({
  children,
  level = 2,
  size,
}: {
  children: ReactNode;
  level?: 2 | 3 | undefined;
  size?: TextSize | undefined;
}) {
  const Tag = level === 2 ? "h2" : "h3";
  return (
    <Tag className={css.heading} data-level={level} data-size={size}>
      {children}
    </Tag>
  );
}

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

/** A block of code, a command or a path: monospaced, scrolls sideways inside itself. */
export function Code({ children, label }: { children: string; label: string }) {
  return (
    <pre className={css.code} aria-label={label} {...scrollable}>
      <code translate="no">{children}</code>
    </pre>
  );
}

/** A keyboard shortcut, one key per item. */
export function Kbd({ keys }: { keys: string[] }) {
  return (
    <span className={css.kbds}>
      {keys.map((key) => (
        <kbd key={key} className={css.kbd}>
          {key}
        </kbd>
      ))}
    </span>
  );
}
