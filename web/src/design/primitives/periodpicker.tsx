import { useEffect, useEffectEvent, useId, useRef, useState, type KeyboardEvent } from "react";
import type { Period } from "../contract/researchHome";
import { useBusy, useSlowTitle } from "./busy";
import { Button } from "./controls";
import { Icon } from "./icons";
import { Portal, usePopup } from "./menu";
import { Spinner } from "./spinner";
import menu from "./menu.module.css";
import {
  QUICK_PERIODS,
  addDays,
  dayOf,
  dayStart,
  dayWords,
  monthWeeks,
  monthWords,
  periodLabel,
  rangeProblems,
  samePeriod,
  shiftMonth,
  type RangeLimits,
} from "./period";
import css from "./periodpicker.module.css";

// The time filter of the Research pages (Summary, Alphas, Runs, Strategies), at the end of the header's actions: a 28 px button
// with the period, and one popup in the look of every other: the quick ranges as a list with the open one marked, and a Custom
// range with From and To (typed `YYYY-MM-DD`, or picked in a month grid by two presses; the arrow keys move the day, Enter picks).
// The picker calls nothing: it says the period the person chose and the page writes it in the address. Under 600 px the popup is a
// sheet from the bottom edge.

export interface PeriodPickerProps {
  value: Period;
  onChange: (period: Period) => void;
  /** The latest day that can be picked: today by the app's clock. */
  today: string;
  /** The day of the first run the app holds; a range cannot start before it. */
  earliest: string | null;
  /** Open at first: the gallery draws the open popup with it. */
  defaultOpen?: boolean | undefined;
  /** The Custom range as written at first (the gallery draws a half-typed one); the open custom period when left out. */
  draft?: { from: string; to: string } | undefined;
  /** The day of the month grid that has the focus at first. */
  focusDay?: string | undefined;
  /** The new period is on its way (the page reads again): a spinner on the button, and the button, the quick ranges and Apply
   * take no press. A change the page makes at once, or a promise it returns, works it out by itself. */
  busy?: boolean | undefined;
  /** The note at the foot of the popup, for a page whose period filters something other than runs. */
  note?: string | undefined;
}

const scrollable = { tabIndex: 0 } as const;
const NOTE = "Filters runs by when they ran. A metric is the latest run inside the period; metrics over the period itself are not available yet.";
const TABBABLE = 'input:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex="-1"])';
const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"] as const;
const WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;

/** The two days a custom range starts from: the open custom period, or the last 7 days up to today. */
function startDraft(value: Period, today: string): { from: string; to: string } {
  return value.kind === "custom" ? { from: value.from, to: value.to } : { from: addDays(today, -6), to: today };
}

export function PeriodPicker(props: PeriodPickerProps) {
  const { value, onChange, today, earliest } = props;
  const id = useId();
  const limits: RangeLimits = { today, earliest };
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(Boolean(props.defaultOpen));
  const [draft, setDraft] = useState(() => props.draft ?? startDraft(value, today));
  // The first day of a range being picked in the grid: the next press is its end.
  const [picking, setPicking] = useState<string | null>(null);
  const [day, setDay] = useState(() => props.focusDay ?? (dayStart(draft.to) !== null ? draft.to : today));
  const month = dayStart(day) === null ? new Date(today) : new Date(dayStart(day) ?? 0);
  const [active, setActive] = useState(() => Math.max(0, QUICK_PERIODS.findIndex((entry) => value.kind === "quick" && entry.id === value.id)));
  const pressed = useRef(false);
  const { busy: waiting, slow, press } = useBusy({ key: "period-picker" });
  const working = Boolean(props.busy) || waiting;
  const slowTitle = useSlowTitle(working && slow);
  const close = () => setOpen(false);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "end");
  const problems = rangeProblems(draft.from, draft.to, limits);
  const valid = problems.from === null && problems.to === null;

  const show = () => {
    pressed.current = true;
    setDraft(props.draft ?? startDraft(value, today));
    setPicking(null);
    setDay(props.focusDay ?? (value.kind === "custom" ? value.to : today));
    setActive(Math.max(0, QUICK_PERIODS.findIndex((entry) => value.kind === "quick" && entry.id === value.id)));
    setOpen(true);
  };
  const hide = () => {
    close();
    trigger?.focus();
  };
  const choose = (period: Period) => {
    if (working) {
      return;
    }
    hide();
    if (!samePeriod(period, value)) {
      press(() => onChange(period));
    }
  };

  // The gallery draws the grid with the focus on a day: the keyboard's place.
  useEffect(() => {
    if (props.focusDay && props.defaultOpen) {
      popup.current?.querySelector<HTMLElement>(`[data-day="${props.focusDay}"]`)?.focus();
    }
  }, [props.focusDay, props.defaultOpen, popup, trigger]);

  // A press opens it with the focus on the open range; one that starts open leaves the focus where it is.
  useEffect(() => {
    if (open && pressed.current) {
      popup.current?.querySelector<HTMLElement>(`.${css.list} [tabindex="0"]`)?.focus();
    }
    pressed.current = false;
  }, [open, popup]);

  // The popup sits at the end of the page: Tab past its last control (or Shift+Tab before its first) closes it and the focus goes
  // back to the trigger, from where the Tab carries on.
  const onTab = useEffectEvent((event: globalThis.KeyboardEvent) => {
    const box = popup.current;
    if (event.key !== "Tab" || !box?.contains(document.activeElement)) {
      return;
    }
    const stops = Array.from(box.querySelectorAll<HTMLElement>(TABBABLE));
    const on = document.activeElement;
    const edge = event.shiftKey ? stops[0] : stops[stops.length - 1];
    if (stops.length === 0 || on === edge) {
      if (event.shiftKey) {
        event.preventDefault();
      }
      trigger?.focus();
      close();
    }
  });
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    document.addEventListener("keydown", onTab);
    return () => document.removeEventListener("keydown", onTab);
  }, [open]);

  // --- the quick ranges ---
  const onListKey = (event: KeyboardEvent<HTMLElement>) => {
    const last = QUICK_PERIODS.length - 1;
    const to =
      event.key === "ArrowDown" ? Math.min(last, active + 1) : event.key === "ArrowUp" ? Math.max(0, active - 1) : event.key === "Home" ? 0 : event.key === "End" ? last : null;
    if (to !== null) {
      event.preventDefault();
      setActive(to);
      popup.current?.querySelectorAll<HTMLElement>(`.${css.list} button`)[to]?.focus();
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      const entry = QUICK_PERIODS[active];
      if (entry) {
        choose({ kind: "quick", id: entry.id });
      }
    }
  };

  // --- the month grid ---
  const [year, monthIndex] = [month.getUTCFullYear(), month.getUTCMonth()];
  const weeks = monthWeeks(year, monthIndex);
  const lowest = earliest ?? "0000-01-01";
  const inLimits = (value: string) => value >= lowest && value <= today;
  const moveDay = (to: string) => {
    const next = to < lowest ? lowest : to > today ? today : to;
    setDay(next);
    // The focus follows the day into the next month once it is drawn.
    requestAnimationFrame(() => popup.current?.querySelector<HTMLElement>(`[data-day="${next}"]`)?.focus());
  };
  const pickDay = (picked: string) => {
    if (picking === null) {
      setDraft({ from: picked, to: picked });
      setPicking(picked);
    } else {
      setDraft(picked < picking ? { from: picked, to: picking } : { from: picking, to: picked });
      setPicking(null);
    }
    setDay(picked);
  };
  const onGridKey = (event: KeyboardEvent<HTMLElement>) => {
    const step: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
    const by = step[event.key];
    if (by !== undefined) {
      event.preventDefault();
      moveDay(addDays(day, by));
    } else if (event.key === "PageUp" || event.key === "PageDown") {
      event.preventDefault();
      const next = shiftMonth(year, monthIndex, event.key === "PageUp" ? -1 : 1);
      moveDay(dayOf(Date.UTC(next.year, next.month, Math.min(new Date(day).getUTCDate(), 28))));
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const weekday = (new Date(day).getUTCDay() + 6) % 7;
      moveDay(addDays(day, event.key === "Home" ? -weekday : 6 - weekday));
    }
  };
  const goMonth = (by: number) => {
    const next = shiftMonth(year, monthIndex, by);
    setDay(dayOf(Date.UTC(next.year, next.month, 1)));
  };
  const lastMonth = shiftMonth(year, monthIndex, -1);
  const canBack = dayOf(Date.UTC(lastMonth.year, lastMonth.month + 1, 0)) >= lowest;
  const canForward = dayOf(Date.UTC(year, monthIndex + 1, 1)) <= today;

  const label = periodLabel(value);
  const messages = [problems.from, problems.to].filter((text): text is string => text !== null);
  const rangeFrom = valid ? draft.from : null;
  const rangeTo = valid ? draft.to : null;
  const inRange = (value: string) => rangeFrom !== null && rangeTo !== null && value >= rangeFrom && value <= rangeTo;

  const field = (key: "from" | "to", name: string) => (
    <label className={css.field}>
      <span className={css.fieldLabel}>{name}</span>
      <input
        className={css.input}
        value={draft[key]}
        inputMode="numeric"
        autoComplete="off"
        spellCheck={false}
        placeholder="YYYY-MM-DD"
        aria-invalid={problems[key] !== null || undefined}
        aria-describedby={messages.length > 0 ? `${id}-problems` : undefined}
        onChange={(event) => {
          setPicking(null);
          setDraft((was) => ({ ...was, [key]: event.target.value.trim() }));
          const typed = event.target.value.trim();
          if (dayStart(typed) !== null) {
            setDay(typed);
          }
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter" && valid) {
            event.preventDefault();
            choose({ kind: "custom", from: draft.from, to: draft.to });
          }
        }}
      />
    </label>
  );

  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={`${menu.trigger} ${css.trigger}`}
        aria-label={`${label}, change the period`}
        title={slowTitle ?? "Period"}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        aria-busy={working || undefined}
        aria-disabled={working || undefined}
        onClick={() => {
          if (working) {
            return;
          }
          if (open) {
            close();
          } else {
            show();
          }
        }}
      >
        {working ? <Spinner /> : <Icon name="clock" size={14} />}
        <span className={css.text}>{label}</span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div ref={popup} id={`${id}-popup`} className={`${menu.popup} ${css.popup}`} style={style} data-sheet={sheet || undefined} role="dialog" aria-label="Period" tabIndex={-1}>
            <div className={css.head}>
              <h2 className={css.title}>Period</h2>
              <button type="button" className={css.close} aria-label="Close Period" onClick={hide}>
                <Icon name="close" size={14} />
              </button>
            </div>
            <div className={css.body} role="region" aria-label="Choose a period" {...scrollable}>
              <div className={css.columns}>
                <section className={css.quick} aria-labelledby={`${id}-quick`}>
                  <h3 id={`${id}-quick`} className={css.heading}>
                    Quick ranges
                  </h3>
                  <div className={css.list} role="group" aria-labelledby={`${id}-quick`}>
                    {QUICK_PERIODS.map((entry, index) => {
                      const current = value.kind === "quick" && value.id === entry.id;
                      return (
                        <button
                          key={entry.id}
                          type="button"
                          className={menu.item}
                          aria-current={current || undefined}
                          aria-disabled={working || undefined}
                          tabIndex={index === active ? 0 : -1}
                          data-active={index === active || undefined}
                          onKeyDown={onListKey}
                          onFocus={() => setActive(index)}
                          onClick={() => choose({ kind: "quick", id: entry.id })}
                        >
                          <span className={menu.itemText}>
                            <span className={menu.itemLabel}>{entry.label}</span>
                          </span>
                          {current ? <Icon name="check" size={14} /> : null}
                        </button>
                      );
                    })}
                  </div>
                </section>
                <section className={css.custom} aria-labelledby={`${id}-custom`}>
                  <h3 id={`${id}-custom`} className={css.heading}>
                    Custom range
                  </h3>
                  <div className={css.fields}>
                    {field("from", "From")}
                    {field("to", "To")}
                  </div>
                  <div id={`${id}-problems`} className={css.problems} role="status" aria-live="polite">
                    {messages.map((text) => (
                      <span key={text} className={css.problem}>
                        <Icon name="alert" size={14} />
                        <span>{text}</span>
                      </span>
                    ))}
                  </div>
                  <div className={css.month}>
                    <button type="button" className={css.step} aria-label="Previous month" disabled={!canBack} onClick={() => goMonth(-1)}>
                      <Icon name="chevronLeft" size={14} />
                    </button>
                    <span className={css.monthName} aria-live="polite">
                      {monthWords(year, monthIndex)}
                    </span>
                    <button type="button" className={css.step} aria-label="Next month" disabled={!canForward} onClick={() => goMonth(1)}>
                      <Icon name="chevronRight" size={14} />
                    </button>
                  </div>
                  <table className={css.grid} aria-label={`${monthWords(year, monthIndex)}, pick the first and the last day`}>
                    <thead>
                      <tr>
                        {WEEKDAYS.map((name, index) => (
                          <th key={name} scope="col" className={css.weekday} abbr={WEEKDAY_NAMES[index]}>
                            {name}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {weeks.map((week) => (
                        <tr key={week[0]}>
                          {week.map((entry) => {
                            const inside = entry.slice(0, 7) === dayOf(Date.UTC(year, monthIndex, 1)).slice(0, 7);
                            if (!inside) {
                              return <td key={entry} className={css.blank} aria-hidden="true" />;
                            }
                            const edge = entry === rangeFrom || entry === rangeTo || (picking !== null && entry === picking);
                            return (
                              <td key={entry} className={css.cell}>
                                <button
                                  type="button"
                                  className={css.day}
                                  data-day={entry}
                                  data-range={inRange(entry) || undefined}
                                  data-edge={edge || undefined}
                                  data-today={entry === today || undefined}
                                  tabIndex={entry === day ? 0 : -1}
                                  disabled={!inLimits(entry)}
                                  aria-pressed={edge || inRange(entry)}
                                  aria-label={`${Number(entry.slice(8))} ${dayWords(entry).split(" ").slice(1).join(" ")}`}
                                  onClick={() => pickDay(entry)}
                                  onKeyDown={onGridKey}
                                  onFocus={() => setDay(entry)}
                                >
                                  {Number(entry.slice(8))}
                                </button>
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className={css.help}>{picking === null ? "Press a day for the first day, then a day for the last." : "Now press the last day."}</p>
                  <div className={css.actions}>
                    <Button label="Cancel" size="sm" variant="secondary" onPress={hide} />
                    <Button label="Apply" size="sm" disabled={!valid} busy={working} onPress={() => choose({ kind: "custom", from: draft.from, to: draft.to })} />
                  </div>
                </section>
              </div>
              <p className={css.note}>{props.note ?? NOTE}</p>
            </div>
          </div>
        </Portal>
      ) : null}
    </>
  );
}
