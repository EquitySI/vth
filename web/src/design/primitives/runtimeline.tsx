import css from "./runtimeline.module.css";
import { useDevice } from "./device";

// What scheduled work did and will do. RunTimeline: one row a schedule, one mark a run, over a time axis.
// RunStrip: the latest runs of one schedule as small blocks. RunLegend: the words for the marks.
// A state is told by colour and shape, and in words by the legend, the mark's title and the row's summary; the
// list of runs beside a timeline is the keyboard's, the screen reader's and a finger's way to the same runs.

export type RunMarkState = "running" | "ok" | "failed" | "timeout" | "skipped" | "upcoming";

const WORDS: Record<RunMarkState, string> = {
  ok: "OK",
  running: "Running",
  failed: "Failed",
  timeout: "Timed out",
  skipped: "Skipped",
  upcoming: "Upcoming",
};

export interface TimelineMark {
  id: string;
  /** Where on the axis, 0 to 1. */
  at: number;
  state: RunMarkState;
  /** Said on hover: "OK, 2026-12-06 01:00 UTC". */
  label: string;
  onPress?: (() => void) | undefined;
}

export interface TimelineRow {
  id: string;
  name: string;
  detail?: string | undefined;
  marks: readonly TimelineMark[];
  onOpen?: (() => void) | undefined;
}

export interface TimelineTick {
  at: number;
  label: string;
}

export interface RunTimelineProps {
  /** The timeline's name, read by screen readers. */
  label: string;
  rows: readonly TimelineRow[];
  ticks: readonly TimelineTick[];
  /** Where now is on the axis, 0 to 1. */
  now: number;
}

const percent = (at: number): string => `${Math.max(0, Math.min(1, at)) * 100}%`;

/** "2 OK, 1 Failed": the marks of a row counted by state. */
function summary(marks: readonly TimelineMark[]): string {
  const counts = (Object.keys(WORDS) as RunMarkState[])
    .map((state) => ({ state, count: marks.filter((mark) => mark.state === state).length }))
    .filter((entry) => entry.count > 0)
    .map((entry) => `${entry.count} ${WORDS[entry.state]}`);
  return counts.length > 0 ? counts.join(", ") : "No runs";
}

export function RunTimeline({ label, rows, ticks, now }: RunTimelineProps) {
  const { platform, widthClass } = useDevice();
  const narrow = platform === "app" && widthClass === "phone";
  // A mark is too small for a finger: on the app the runs open from the list under the timeline.
  const touch = platform === "app";
  return (
    <div role="group" aria-label={label} className={css.timeline} data-narrow={narrow || undefined} data-touch={touch || undefined}>
      <div className={css.row} data-axis aria-hidden="true">
        <span className={css.name} />
        <span className={css.track}>
          {ticks.map((tick, index) => (
            <span key={tick.at} className={css.tick} data-odd={index % 2 === 1 || undefined} style={{ insetInlineStart: percent(tick.at) }}>
              {tick.label}
            </span>
          ))}
          <span className={css.nowWord} style={{ insetInlineStart: percent(now) }}>
            now
          </span>
        </span>
      </div>
      <ul className={css.rows}>
        {rows.map((row) => (
          <li key={row.id} className={css.row}>
            <span className={css.name}>
              {row.onOpen ? (
                <button type="button" className={css.open} onClick={row.onOpen}>
                  {row.name}
                </button>
              ) : (
                <span className={css.title}>{row.name}</span>
              )}
              {row.detail ? <span className={css.detail}>{row.detail}</span> : null}
            </span>
            <span className={css.track} data-dense={row.marks.length > 40 || undefined}>
              <span className={css.hidden}>{summary(row.marks)}</span>
              {ticks.map((tick) => (
                <span key={tick.at} className={css.grid} style={{ insetInlineStart: percent(tick.at) }} aria-hidden="true" />
              ))}
              <span className={css.now} style={{ insetInlineStart: percent(now) }} aria-hidden="true" />
              {row.marks.map((mark) =>
                mark.onPress && !touch ? (
                  <button
                    key={mark.id}
                    type="button"
                    tabIndex={-1}
                    aria-hidden="true"
                    className={css.mark}
                    data-state={mark.state}
                    data-press
                    title={mark.label}
                    style={{ insetInlineStart: percent(mark.at) }}
                    onClick={mark.onPress}
                  />
                ) : (
                  <span key={mark.id} aria-hidden="true" className={css.mark} data-state={mark.state} title={mark.label} style={{ insetInlineStart: percent(mark.at) }} />
                ),
              )}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function RunLegend({ states }: { states: readonly RunMarkState[] }) {
  return (
    <ul className={css.legend} aria-label="Key to the marks">
      {states.map((state) => (
        <li key={state}>
          <span className={css.swatch} data-state={state} aria-hidden="true" />
          {WORDS[state]}
        </li>
      ))}
    </ul>
  );
}

/** The latest runs, oldest first; the newest one's word is written after them. */
export function RunStrip({ runs }: { runs: readonly { id: string; state: RunMarkState; label: string }[] }) {
  const newest = runs.at(-1);
  if (!newest) {
    return <span className={css.none}>Never run</span>;
  }
  return (
    <span className={css.strip}>
      {runs.map((run) => (
        <span key={run.id} className={css.swatch} data-state={run.state} title={run.label} aria-hidden="true" />
      ))}
      <span className={css.word}>{WORDS[newest.state]}</span>
      <span className={css.hidden}>{`. Latest runs, oldest first: ${runs.map((run) => WORDS[run.state]).join(", ")}`}</span>
    </span>
  );
}
