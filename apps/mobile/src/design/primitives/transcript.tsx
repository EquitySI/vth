import { useRef, useState, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View, type NativeScrollEvent, type NativeSyntheticEvent, type ScrollViewInstance } from "react-native";
import { borderWidth, layout, radius, space, target } from "../tokens/tokens";
import { DaySeparator } from "./chat";
import { Button } from "./controls";
import { Icon } from "./icons";
import { InkContext, shadow, size as scale, useColors, useReduceMotion } from "./theme";

// The log of a chat: the rows of one conversation in a centred column. It scrolls itself, stays at the newest row while
// the person has not scrolled up, draws the newest 60 rows of a long chat ("Show 60 earlier" for the rest) and offers
// "Jump to latest" when the person is away from the end. What a screen reader hears is `announce`, once per answer.

export const WINDOW_SIZE = 60;

export interface RowWindow {
  /** The index of the first row drawn, and so how many are before it. */
  from: number;
  /** How many rows the next "Show earlier" adds. */
  step: number;
}

/** The rows to draw out of `total`, given `extra` earlier rows that were asked for. */
export function windowOf(total: number, extra: number, size: number = WINDOW_SIZE): RowWindow {
  const from = Math.max(0, total - Math.max(size, 1) - Math.max(extra, 0));
  return { from, step: Math.min(from, Math.max(size, 1)) };
}

/** Whether the end of a scroller is close enough that new content should keep it there. */
export function nearEnd(contentHeight: number, top: number, height: number, slack = 48): boolean {
  return contentHeight - top - height <= slack;
}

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

export function Transcript({ label, rows, busy = false, announce = "", windowSize = WINDOW_SIZE, head, tail, empty, openAway = false }: TranscriptProps) {
  const colors = useColors();
  const reduce = useReduceMotion();
  const box = useRef<ScrollViewInstance>(null);
  const top = useRef(0);
  const pinned = useRef(!openAway);
  const [away, setAway] = useState(openAway);
  const [extra, setExtra] = useState(0);
  const { from, step } = windowOf(rows.length, extra, windowSize);

  const pin = (on: boolean) => {
    pinned.current = on;
    setAway(!on);
  };
  const onScroll = ({ nativeEvent: { contentOffset, contentSize, layoutMeasurement } }: NativeSyntheticEvent<NativeScrollEvent>) => {
    // Content that grows below also ends "near the end"; only a move up is the person leaving it.
    pin(nearEnd(contentSize.height, contentOffset.y, layoutMeasurement.height) || (pinned.current && contentOffset.y >= top.current));
    top.current = contentOffset.y;
  };
  const keepEnd = () => {
    if (pinned.current) {
      box.current?.scrollToEnd({ animated: false });
    }
  };
  return (
    <View style={{ flex: 1, minHeight: 0 }}>
      <ScrollView
        ref={box}
        accessibilityRole="list"
        accessibilityLabel={label}
        accessibilityState={{ busy }}
        keyboardShouldPersistTaps="handled"
        // "Show earlier" adds rows above: what the person was reading stays where it was.
        maintainVisibleContentPosition={{ minIndexForVisible: 1 }}
        onContentSizeChange={keepEnd}
        onLayout={keepEnd}
        onScroll={onScroll}
        scrollEventThrottle={64}
        style={{ flex: 1 }}
        contentContainerStyle={{ alignSelf: "center", gap: space[3], maxWidth: layout.chat, padding: space[4], width: "100%" }}
      >
        <View key="head" collapsable={false} style={{ gap: space[3] }}>
          {head}
          {from > 0 ? (
            <View style={{ alignSelf: "center" }}>
              <Button variant="secondary" size="sm" label={`Show ${step} earlier`} onPress={() => setExtra(extra + step)} />
            </View>
          ) : null}
          {rows.length === 0 ? empty : null}
        </View>
        {rows.slice(from).map((row) => (
          <View key={row.id} testID="transcript-row" collapsable={false} style={{ gap: space[3], minWidth: 0 }}>
            {row.day ? <DaySeparator label={row.day} /> : null}
            {row.node}
          </View>
        ))}
        {tail}
      </ScrollView>
      {away ? (
        <Pressable
          accessibilityRole="button"
          onPress={() => {
            pin(true);
            box.current?.scrollToEnd({ animated: !reduce });
          }}
          style={{ ...shadow.popover, alignItems: "center", alignSelf: "center", backgroundColor: colors.bg.raised, borderColor: colors.border.strong, borderRadius: radius.pill, borderWidth: borderWidth.thin, bottom: space[3], flexDirection: "row", gap: space[1], minHeight: target.touch, paddingHorizontal: space[4], position: "absolute" }}
        >
          <InkContext.Provider value={colors.text.default}>
            <Icon name="arrowDown" size={14} />
          </InkContext.Provider>
          <NativeText style={{ color: colors.text.default, fontSize: scale.sm }}>Jump to latest</NativeText>
        </Pressable>
      ) : null}
      <View accessibilityLiveRegion="polite" style={{ height: 0, overflow: "hidden" }}>
        <NativeText>{announce}</NativeText>
      </View>
    </View>
  );
}
