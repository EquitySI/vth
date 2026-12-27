import { Dimensions, StyleSheet, type TextStyle } from "react-native";
import { fireEvent, screen } from "@testing-library/react-native";
import { timelineOf, type RunRange } from "../../../screens/schedules/timeline";
import { TextScaleContext } from "../../../theme/ThemeProvider";
import { axisWords, type AxisWord } from "../axiswords";
import { RunTimeline } from "../runtimeline";
import { renderIn } from "./harness";

// The words over the runs of a schedule: "now" and the dates or hours. None lies over another one and none leaves the chart,
// whatever the time of day, the range, the width of the chart and the size of the text.

/** The widest a letter is, in parts of the text size: read from Inter, which is as wide as the fonts of the phones or wider. */
const WIDEST: Readonly<Record<string, number>> = { "-": 0.455, ":": 0.284, " ": 0.264, w: 0.833, n: 0.602, o: 0.595, b: 0.612, "â": 0.565, y: 0.575, g: 0.613, i: 0.257, "ờ": 0.594 };
const DIGIT = { regular: 0.63, bold: 0.666 };
const drawnWidth = (label: string, weight: keyof typeof DIGIT, fontSize: number) => [...label].reduce((sum, letter) => sum + (WIDEST[letter] ?? DIGIT[weight]), 0) * fontSize;

const TIMES = ["00:01", "00:30", "03:00", "06:20", "11:54", "12:00", "17:45", "21:10", "23:30", "23:59"];
const RANGES: RunRange[] = ["24h", "7d"];
/** The chart on a small phone, on the phone of the finding, beside a list, and alone on a tablet. */
const WIDTHS = [288, 332, 560, 1120];
/** The text of the app at its normal and its largest size, and that with the largest text of the phone too. */
const SIZES = [12, 16, 32];
const NOW_WORDS = ["now", "bây giờ"];

const detail = { id: "s", name: "Brief", next_runs: [], status: "active" } as unknown as Parameters<typeof timelineOf>[0];
const lineAt = (time: string, range: RunRange) => timelineOf(detail, [], range, new Date(`2026-12-27T${time}:00Z`));
const cases = TIMES.flatMap((time) => RANGES.flatMap((range) => WIDTHS.flatMap((width) => SIZES.flatMap((fontSize) => NOW_WORDS.map((nowWord) => ({ time, range, width, fontSize, nowWord }))))));
const asked = ({ time, range, width, fontSize, nowWord }: (typeof cases)[number]) => {
  const { ticks, now } = lineAt(time, range);
  return axisWords({ ticks, now, nowWord, width, fontSize });
};

/** Where a word is drawn: the letters in the middle of its box, on a line as high as they are. */
const drawn = (word: AxisWord, weight: keyof typeof DIGIT, fontSize: number) => {
  const width = Math.max(word.width, drawnWidth(word.label, weight, fontSize));
  const middle = word.left + word.width / 2;
  return { label: word.label, left: middle - width / 2, right: middle + width / 2, top: word.top, bottom: word.top + 1.21 * fontSize };
};

it("keeps every word inside the chart, and none over another", () => {
  const wrong: string[] = [];
  for (const one of cases) {
    const axis = asked(one);
    const words = [drawn(axis.now, "bold", one.fontSize), ...axis.ticks.map((tick) => drawn(tick, "regular", one.fontSize))];
    const where = `${one.time} ${one.range} ${one.width} pt, text ${one.fontSize}`;
    words.forEach((word, at) => {
      if (word.left < 0 || word.right > one.width || word.top < 0 || word.bottom > axis.height) {
        wrong.push(`${where}: "${word.label}" leaves the chart`);
      }
      for (const other of words.slice(at + 1)) {
        if (word.left < other.right && other.left < word.right && word.top < other.bottom && other.top < word.bottom) {
          wrong.push(`${where}: "${word.label}" and "${other.label}" lie over each other`);
        }
      }
    });
  }
  expect(wrong.slice(0, 12)).toEqual([]);
});

it("always has now, and dates or hours, each in the middle over its line", () => {
  for (const one of cases) {
    const axis = asked(one);
    const { ticks, now } = lineAt(one.time, one.range);
    expect(axis.now.label).toBe(one.nowWord);
    expect(axis.ticks.length).toBeGreaterThan(0);
    for (const word of axis.ticks) {
      const tick = ticks.find(({ label, at }) => label === word.label && Math.abs(at * one.width - (word.left + word.width / 2)) < 0.01);
      expect(tick).toBeDefined();
    }
    expect(Math.abs(now * one.width - (axis.now.left + axis.now.width / 2))).toBeLessThan(one.width * 0.2);
  }
});

it("leaves out no more than it has to: every date on a tablet, every other one on a phone", () => {
  const labels = (width: number, fontSize: number) => asked({ time: "11:54", range: "7d", width, fontSize, nowWord: "now" }).ticks.map(({ label }) => label);
  expect(labels(1120, 12)).toEqual(["12-21", "12-22", "12-23", "12-24", "12-25", "12-26", "12-27", "12-28", "12-29"]);
  expect(labels(332, 12)).toEqual(["12-21", "12-23", "12-25", "12-27"]);
  expect(labels(332, 16)).toEqual(["12-22", "12-24", "12-26", "12-28"]);
});

it("keeps the word now inside at both ends of the chart", () => {
  for (const now of [0, 0.01, 0.5, 0.99, 1]) {
    const word = axisWords({ ticks: [], now, nowWord: "bây giờ", width: 332, fontSize: 16 }).now;
    expect(word.left).toBeGreaterThanOrEqual(0);
    expect(word.left + word.width).toBeLessThanOrEqual(332);
  }
});

it.each([
  ["normal", 1, 12],
  ["largest", 1.3, 16],
])("draws them at the %s text once the chart is measured, on two lines that are high enough", async (_size, scale, fontSize) => {
  const { row, ticks, now } = lineAt("11:54", "7d");
  await renderIn(
    <TextScaleContext.Provider value={scale}>
      <RunTimeline label="Runs" rows={[row]} ticks={ticks} now={now} />
    </TextScaleContext.Provider>,
    "light",
    "vi",
  );
  const axis = () => screen.getByTestId("run-axis", { includeHiddenElements: true });
  const flat = (style: unknown) => StyleSheet.flatten(style as TextStyle) ?? {};
  expect(screen.queryByText("bây giờ", { includeHiddenElements: true })).toBeNull();
  await fireEvent(axis(), "layout", { nativeEvent: { layout: { x: 0, y: 0, width: 332, height: 40 } } });

  const { fontScale } = Dimensions.get("window");
  const wanted = axisWords({ ticks, now, nowWord: "bây giờ", width: 332, fontSize: fontSize * fontScale });
  expect(flat(axis().props.style).height).toBe(wanted.height);
  for (const word of [wanted.now, ...wanted.ticks]) {
    const style = flat(screen.getByText(word.label, { includeHiddenElements: true }).props.style);
    expect([style.left, style.top, style.width, style.fontSize]).toEqual([word.left, word.top, word.width, fontSize]);
  }
  expect(screen.queryAllByText(/^12-/, { includeHiddenElements: true })).toHaveLength(wanted.ticks.length);
});
