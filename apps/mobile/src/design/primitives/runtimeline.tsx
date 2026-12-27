import { useContext, useState } from "react";
import { Pressable, Text as NativeText, View, useWindowDimensions, type TextStyle } from "react-native";
import { TextScaleContext } from "../../theme/ThemeProvider";
import { useT } from "../i18n";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import type { ColorTheme } from "../tokens/tokens";
import { axisWords, type AxisWord } from "./axiswords";
import { size as scale, useColors, weight as weights } from "./theme";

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
  /** Said on a long press: "OK, 2026-12-06 01:00 UTC". */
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

const percent = (at: number): `${number}%` => `${Math.max(0, Math.min(1, at)) * 100}%`;

/** The color a mark of a state is drawn in; the state is also a word and a shape, never color alone. */
function fillOf(colors: ColorTheme, state: RunMarkState): string {
  return {
    ok: colors.status.successFill,
    running: colors.status.infoFill,
    failed: colors.status.dangerFill,
    timeout: colors.status.warningFill,
    skipped: colors.text.faint,
    upcoming: "transparent",
  }[state];
}

/** "2 OK, 1 Failed": the marks of a row counted by state. */
function summary(marks: readonly TimelineMark[]): string {
  const counts = (Object.keys(WORDS) as RunMarkState[])
    .map((state) => ({ state, count: marks.filter((mark) => mark.state === state).length }))
    .filter((entry) => entry.count > 0)
    .map((entry) => `${entry.count} ${WORDS[entry.state]}`);
  return counts.length > 0 ? counts.join(", ") : "No runs";
}

function Swatch({ state }: { state: RunMarkState }) {
  const colors = useColors();
  return (
    <View
      accessible={false}
      style={{ backgroundColor: fillOf(colors, state), borderColor: state === "upcoming" ? colors.text.muted : fillOf(colors, state), borderRadius: state === "failed" ? 2 : radius.pill, borderWidth: borderWidth.focus, height: 10, width: 10 }}
    />
  );
}

/** The words over the chart. They come once its width is measured; their room is there from the start. */
function AxisLine({ ticks, now }: Pick<RunTimelineProps, "ticks" | "now">) {
  const colors = useColors();
  const t = useT();
  const [width, setWidth] = useState(0);
  const { fontScale } = useWindowDimensions();
  const fontSize = Math.round(scale.xs * useContext(TextScaleContext)) * fontScale;
  const axis = axisWords({ ticks, now, nowWord: t("now"), width, fontSize });
  const draw = (word: AxisWord, style: TextStyle) => (
    <NativeText key={`${word.top} ${word.left}`} numberOfLines={1} style={[{ fontSize: scale.xs, left: word.left, position: "absolute", textAlign: "center", top: word.top, width: word.width }, style]}>
      {word.label}
    </NativeText>
  );
  return (
    <View
      accessible={false}
      importantForAccessibility="no-hide-descendants"
      testID="run-axis"
      onLayout={(event) => setWidth(event.nativeEvent.layout.width)}
      style={{ height: axis.height, marginTop: space[1] }}
    >
      {width > 0 ? (
        <>
          {axis.ticks.map((word) => draw(word, { color: colors.text.muted }))}
          {draw(axis.now, { color: colors.status.info, fontWeight: weights.bold })}
        </>
      ) : null}
    </View>
  );
}

/** The runs of schedules on a time axis: on the phone and the tablet the marks are drawn, not pressed; the row's name
 * opens the schedule, and the word under it says what its marks add up to. */
export function RunTimeline({ label, rows, ticks, now }: RunTimelineProps) {
  const colors = useColors();
  return (
    <View accessibilityLabel={label} style={{ gap: space[2], minWidth: 0 }}>
      <AxisLine ticks={ticks} now={now} />
      {rows.map((row) => (
        <View key={row.id} style={{ gap: space[1] }}>
          {row.onOpen ? (
            <Pressable accessibilityRole="button" onPress={row.onOpen} style={{ justifyContent: "center", minHeight: target.touch }}>
              <NativeText style={{ color: colors.text.link, fontSize: scale.md, fontWeight: weights.medium }}>{row.name}</NativeText>
            </Pressable>
          ) : (
            <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.medium }}>{row.name}</NativeText>
          )}
          {row.detail ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{row.detail}</NativeText> : null}
          <View accessibilityLabel={summary(row.marks)} accessible style={{ backgroundColor: colors.bg.raised, borderRadius: radius.sm, height: 20 }}>
            {ticks.map((tick) => (
              <View key={tick.at} accessible={false} style={{ backgroundColor: colors.border.default, bottom: 0, left: percent(tick.at), position: "absolute", top: 0, width: 1 }} />
            ))}
            <View accessible={false} style={{ backgroundColor: colors.status.infoFill, bottom: 0, left: percent(now), position: "absolute", top: 0, width: 2 }} />
            {row.marks.map((mark) => (
              <View
                key={mark.id}
                accessible={false}
                accessibilityHint={mark.label}
                style={{ backgroundColor: fillOf(colors, mark.state), borderColor: mark.state === "upcoming" ? colors.text.muted : fillOf(colors, mark.state), borderRadius: mark.state === "failed" ? 2 : radius.pill, borderWidth: 1, height: 10, left: percent(mark.at), marginLeft: -5, position: "absolute", top: 4, width: 10 }}
              />
            ))}
          </View>
        </View>
      ))}
    </View>
  );
}

export function RunLegend({ states }: { states: readonly RunMarkState[] }) {
  const colors = useColors();
  return (
    <View accessibilityLabel="Key to the marks" style={{ flexDirection: "row", flexWrap: "wrap", gap: space[3] }}>
      {states.map((state) => (
        <View key={state} style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
          <Swatch state={state} />
          <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>{WORDS[state]}</NativeText>
        </View>
      ))}
    </View>
  );
}

/** The latest runs, oldest first; the newest one's word is written after them. */
export function RunStrip({ runs }: { runs: readonly { id: string; state: RunMarkState; label: string }[] }) {
  const colors = useColors();
  const newest = runs.at(-1);
  if (!newest) {
    return <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>Never run</NativeText>;
  }
  return (
    <View accessible accessibilityLabel={`${WORDS[newest.state]}. Latest runs, oldest first: ${runs.map((run) => WORDS[run.state]).join(", ")}`} style={{ alignItems: "center", flexDirection: "row", gap: space[1] }}>
      {runs.map((run) => (
        <Swatch key={run.id} state={run.state} />
      ))}
      <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>{WORDS[newest.state]}</NativeText>
    </View>
  );
}
