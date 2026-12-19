import { useEffect, useRef } from "react";
import css from "./logpanel.module.css";

// The tail of a job's log: monospace lines, with their time when the job gives one, in a box of fixed height that
// scrolls on its own and follows the newest line. The box takes the focus so a keyboard can scroll it. The lines are
// the program's own words: never translated.

export interface LogLine {
  /** The time as shown: "09:41:07"; none when the job gives none. */
  at?: string | undefined;
  text: string;
  error?: boolean | undefined;
}

export interface LogPanelProps {
  /** What the log is, for a screen reader: "Install log of VN30 daily". */
  label: string;
  lines: readonly LogLine[];
  /** What the box says with no line yet. */
  empty?: string | undefined;
  /** Rows of text the box shows at once; default 8. */
  rows?: 4 | 6 | 8 | 12 | undefined;
}

// A region that scrolls takes the focus (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export function LogPanel({ label, lines, empty, rows }: LogPanelProps) {
  const box = useRef<HTMLDivElement>(null);
  const count = lines.length;
  const last = lines[count - 1]?.text;
  useEffect(() => {
    const log = box.current;
    if (log && count > 0) {
      log.scrollTop = log.scrollHeight;
    }
  }, [count, last]);
  return (
    <div ref={box} className={css.log} role="log" aria-label={label} data-rows={rows ?? 8} {...scrollable}>
      {count === 0 ? (
        <p className={css.empty}>{empty ?? "No output yet."}</p>
      ) : (
        <ol className={css.lines}>
          {lines.map((line, at) => (
            <li key={`${at}:${line.at ?? ""}`} className={css.line} data-timed={line.at ? true : undefined} data-error={line.error || undefined}>
              {line.at ? <span className={css.time}>{line.at}</span> : null}
              <span className={css.text} translate="no">
                {line.text}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
