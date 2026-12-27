import type { TimelineTick } from "./runtimeline";
import { space } from "../tokens/tokens";

// Where the words over a time axis stand, as the design has them: "now" on a line of its own, the dates or hours on the line
// under it, each in the middle over its mark. A date that would touch the one before it, or leave the chart, is left out.

export interface AxisWord {
  label: string;
  /** The box of the word, in points from the corner of the axis; the word is in the middle of it. */
  left: number;
  top: number;
  width: number;
}

export interface Axis {
  now: AxisWord;
  ticks: AxisWord[];
  /** Of both lines. */
  height: number;
}

export interface AxisOptions {
  ticks: readonly TimelineTick[];
  /** Where now is on the axis, 0 to 1. */
  now: number;
  /** "now" in the person's language. */
  nowWord: string;
  /** The measured width of the chart. */
  width: number;
  /** As it is drawn: the size of the app with the one of the phone. */
  fontSize: number;
}

/** A line of text, in parts of its size: with room for the marks of a Vietnamese letter. */
const LINE = 1.4;

/** At least as wide as the word is drawn, bold too, in parts of the text size: a digit is under 0.67 of it. */
const widthOf = (label: string): number => [...label].reduce((sum, letter) => sum + (/[-:]/.test(letter) ? 0.46 : /\d/.test(letter) ? 0.67 : 0.8), 0);

export function axisWords({ ticks, now, nowWord, width, fontSize }: AxisOptions): Axis {
  const line = Math.ceil(fontSize * LINE);
  const over = (label: string, at: number, top: number): AxisWord => {
    const wide = widthOf(label) * fontSize;
    return { label, left: at * width - wide / 2, top, width: wide };
  };
  const word = over(nowWord, now, 0);
  const shown: AxisWord[] = [];
  let free = 0;
  for (const tick of ticks) {
    const date = over(tick.label, tick.at, line);
    if (date.left >= free && date.left + date.width <= width) {
      shown.push(date);
      free = date.left + date.width + space[1];
    }
  }
  return { now: { ...word, left: Math.max(0, Math.min(width - word.width, word.left)) }, ticks: shown, height: 2 * line };
}
