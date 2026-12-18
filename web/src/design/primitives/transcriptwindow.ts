// A long chat draws its newest rows only: `size` of them, and `step` more each time "Show earlier" is pressed.
// Pure, so a test can check the arithmetic and the transcript just draws what it says.

export interface RowWindow {
  /** The index of the first row drawn. */
  from: number;
  /** How many rows are before it, not drawn. */
  hidden: number;
  /** How many the next "Show earlier" reveals. */
  step: number;
}

export const WINDOW_SIZE = 60;

/** The rows to draw out of `total`, given `extra` earlier rows that were asked for. */
export function windowOf(total: number, extra: number, size: number = WINDOW_SIZE): RowWindow {
  const visible = Math.max(size, 1) + Math.max(extra, 0);
  const from = Math.max(0, total - visible);
  return { from, hidden: from, step: Math.min(from, Math.max(size, 1)) };
}

/** Whether the end of a scroller is close enough that new content should keep it pinned there. */
export function nearEnd(scrollHeight: number, scrollTop: number, clientHeight: number, slack = 48): boolean {
  return scrollHeight - scrollTop - clientHeight <= slack;
}
