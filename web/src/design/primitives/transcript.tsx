import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { DaySeparator } from "./chat";
import { useDevice } from "./device";
import { Icon } from "./icons";
import { useReducedMotion } from "./motion";
import css from "./transcript.module.css";
import { WINDOW_SIZE, nearEnd, windowOf } from "./transcriptwindow";

// The log of a chat (UX-05): the rows of one conversation in a centred column. It scrolls itself, stays pinned to
// the newest row while the person has not scrolled up, draws a long chat in a window (the newest rows, "Show
// earlier" for the rest) and offers "Jump to latest" when the person is away from the end. It is a `log` region;
// while an answer streams it is `aria-busy`, and what a screen reader hears is `announce`, said once per answer.

// A log that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

export interface TranscriptRowData {
  id: string;
  /** The words of a day separator drawn before this row, where the day changes. */
  day?: string | null | undefined;
  node: ReactNode;
}

export interface TranscriptProps {
  /** What the log is: "Messages with Chief of staff". */
  label: string;
  rows: readonly TranscriptRowData[];
  /** Changes whenever the content grows (a new row, a longer text): the log follows the end while it is there. */
  follow: string;
  /** An answer is streaming. */
  busy?: boolean | undefined;
  /** Said politely when it changes: "Researcher replied". */
  announce?: string | undefined;
  /** How many of the newest rows are drawn at first. */
  windowSize?: number | undefined;
  /** Before the first row (a line about where the chat came from). */
  head?: ReactNode;
  /** After the last row (a reply written elsewhere, "Still working..."). */
  tail?: ReactNode;
  /** In place of the rows when there are none. */
  empty?: ReactNode;
  /** Draw it opened away from the end, as when the person has scrolled up. */
  openAway?: boolean | undefined;
}

export function Transcript({ label, rows, follow, busy = false, announce, windowSize = WINDOW_SIZE, head, tail, empty, openAway = false }: TranscriptProps) {
  const { platform } = useDevice();
  const reduced = useReducedMotion();
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(!openAway);
  const grown = useRef<number | null>(null);
  const [extra, setExtra] = useState(0);
  const [away, setAway] = useState(openAway);
  const shown = windowOf(rows.length, extra, windowSize);
  const visible = rows.slice(shown.from);

  useLayoutEffect(() => {
    const element = box.current;
    if (!element) {
      return;
    }
    if (grown.current !== null) {
      // "Show earlier" added rows above: keep what the person was reading where it was.
      element.scrollTop += element.scrollHeight - grown.current;
      grown.current = null;
    } else if (pinned.current) {
      element.scrollTop = element.scrollHeight;
    }
  }, [follow, shown.from]);

  useLayoutEffect(() => {
    const element = box.current;
    if (element && openAway) {
      element.scrollTop = 0;
    }
  }, [openAway]);

  const onScroll = () => {
    const element = box.current;
    if (element) {
      const end = nearEnd(element.scrollHeight, element.scrollTop, element.clientHeight);
      pinned.current = end;
      setAway(!end);
    }
  };
  const toEnd = () => {
    const element = box.current;
    if (element) {
      pinned.current = true;
      element.scrollTo({ top: element.scrollHeight, behavior: reduced ? "auto" : "smooth" });
    }
  };
  const earlier = () => {
    grown.current = box.current?.scrollHeight ?? null;
    setExtra(extra + shown.step);
  };
  const touch = platform === "app" || undefined;
  return (
    <div className={css.wrap}>
      <div ref={box} className={css.log} role="log" aria-label={label} aria-busy={busy || undefined} aria-live={busy ? "off" : undefined} {...scrollable} onScroll={onScroll}>
        <div className={css.column} data-long={rows.length > windowSize || undefined}>
          {head}
          {shown.hidden > 0 ? (
            <div className={css.earlier}>
              <button type="button" className={css.earlierButton} data-touch={touch} onClick={earlier}>
                {`Show ${shown.step} earlier`}
              </button>
            </div>
          ) : null}
          {rows.length === 0 ? empty : null}
          {visible.map((row) => (
            <div key={row.id} className={css.row}>
              {row.day ? <DaySeparator label={row.day} /> : null}
              {row.node}
            </div>
          ))}
          {tail}
        </div>
      </div>
      {away ? (
        <button type="button" className={css.jump} data-touch={touch} onClick={toEnd}>
          <Icon name="arrowDown" size={14} />
          <span>Jump to latest</span>
        </button>
      ) : null}
      <span className={css.status} role="status">
        {announce ?? ""}
      </span>
    </div>
  );
}
