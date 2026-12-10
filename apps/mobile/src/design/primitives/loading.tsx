import { createContext, useContext, useEffect, useId, useState, useSyncExternalStore } from "react";
import { Animated, Easing, Text as NativeText, View, type DimensionValue, type ViewStyle } from "react-native";
import { useT } from "../i18n";
import { app, borderWidth, radius, space, target } from "../tokens/tokens";
import { useInGroupCard } from "./grouped";
import { SpinnerRing } from "./spinner";
import { size as scale, useColors, useReduceMotion, withAlpha } from "./theme";

// The shared loading parts: one component, one shape per kind of content. The bars are drawings
// and hidden from a screen reader; each part has its name, and only the first part of a load says "Loading".
// On the phone and the tablet every `rows` and `table` is drawn as `grouped` rows.

export type LoadingShape =
  | "rows"
  | "table"
  | "grouped"
  | "figures"
  | "cards"
  | "detail"
  | "chart"
  | "text"
  | "code"
  | "chat";

export interface SkeletonProps {
  /** What is loading ("Loading the runs"): the part's name. */
  label: string;
  /** The shape of the content that is on its way. On the phone and the tablet `rows` and `table` are grouped rows. */
  shape?: LoadingShape | undefined;
  /** How many rows, lines, figures, cards or messages. */
  rows?: number | undefined;
  /** The wait is long: say so under the placeholders ("Still working..."). */
  slow?: boolean | undefined;
  slowText?: string | undefined;
}

const COUNT: Record<LoadingShape, number> = {
  rows: 4,
  table: 5,
  grouped: 4,
  figures: 4,
  cards: 3,
  detail: 6,
  chart: 1,
  text: 4,
  code: 8,
  chat: 3,
};

/** Widths that repeat down a list, so it reads as words and not as a block. */
const WIDTHS: readonly DimensionValue[] = ["80%", "60%", "90%", "50%", "70%"];
const width = (index: number): DimensionValue => WIDTHS[index % WIDTHS.length] ?? "80%";

function list(count: number) {
  return Array.from({ length: count }, (_, index) => index);
}

/** The moving light: one turn of 0 to 1 that every bar of a part follows, so they shine together. */
const LightContext = createContext<Animated.Value | null>(null);

/** One bar: a hairline-gray block; a light crosses it while the system allows motion. */
function Bar({ style }: { style?: ViewStyle | undefined }) {
  const colors = useColors();
  const light = useContext(LightContext);
  const [span, setSpan] = useState(0);
  return (
    <View
      accessible={false}
      testID="skeleton-bar"
      onLayout={(event) => setSpan(event.nativeEvent.layout.width)}
      style={[{ backgroundColor: colors.app.fill, borderRadius: radius.sm, overflow: "hidden" }, style]}
    >
      {light && span > 0 ? (
        <Animated.View
          testID="skeleton-light"
          style={{
            backgroundColor: withAlpha(colors.text.default, 0.06),
            bottom: 0,
            left: 0,
            position: "absolute",
            top: 0,
            transform: [{ translateX: light.interpolate({ inputRange: [0, 1], outputRange: [-0.7 * span, 1.7 * span] }) }],
            width: span * 0.4,
          }}
        />
      ) : null}
    </View>
  );
}

const line: ViewStyle = { height: 12 };
const small: ViewStyle = { height: 9 };

function Drawing({ shape, count }: { shape: LoadingShape; count: number }) {
  const colors = useColors();
  const inCard = useInGroupCard();
  const card: ViewStyle = { backgroundColor: inCard ? "transparent" : colors.bg.surface, borderRadius: app.cardRadius };
  switch (shape) {
    case "rows":
      return (
        <View style={{ gap: space[1] }}>
          {list(count).map((index) => (
            <Bar key={index} style={{ height: target.row - space[3], width: width(index) }} />
          ))}
        </View>
      );
    case "table":
      return (
        <View>
          {list(count + 1).map((index) => (
            <View
              key={index}
              style={{
                alignItems: "center",
                borderBottomColor: colors.border.default,
                borderBottomWidth: borderWidth.thin,
                flexDirection: "row",
                gap: space[4],
                minHeight: target.row,
                paddingHorizontal: space[2],
              }}
            >
              {[0, 2, 4, 1, 3].map((shift, cell) => (
                <Bar key={cell} style={{ flex: cell === 0 ? 2 : 1, height: index === 0 ? 9 : 12 }} />
              ))}
            </View>
          ))}
        </View>
      );
    case "grouped":
      return (
        <View style={card}>
          {list(count).map((index) => (
            <View
              key={index}
              style={{
                alignItems: "center",
                borderTopColor: colors.app.line,
                borderTopWidth: index === 0 ? 0 : borderWidth.thin,
                flexDirection: "row",
                gap: space[3],
                minHeight: 60,
                paddingHorizontal: space[4],
              }}
            >
              <Bar style={{ borderRadius: radius.pill, height: app.dot, width: app.dot }} />
              <View style={{ flex: 1, gap: space[2], minWidth: 0 }}>
                <Bar style={{ ...line, width: width(index) }} />
                <Bar style={{ ...small, width: width(index + 3) }} />
              </View>
              <Bar style={{ ...small, width: 40 }} />
            </View>
          ))}
        </View>
      );
    case "figures":
      return (
        <View style={{ ...card, flexDirection: "row", flexWrap: "wrap", gap: space[4], padding: space[5] }}>
          {list(count).map((index) => (
            <View key={index} style={{ flexBasis: "40%", flexGrow: 1, gap: space[2] }}>
              <Bar style={{ ...small, width: width(index + 1) }} />
              <Bar style={{ height: 20, width: width(index + 3) }} />
            </View>
          ))}
        </View>
      );
    case "cards":
      return (
        <View style={{ gap: space[3] }}>
          {list(count).map((index) => (
            <View key={index} style={{ ...card, gap: space[3], padding: space[4] }}>
              <Bar style={{ height: 20, width: width(index + 1) }} />
              <Bar style={{ ...small, width: width(index) }} />
              <Bar style={{ ...small, width: width(index + 2) }} />
              <Bar style={{ ...small, width: width(index + 3) }} />
            </View>
          ))}
        </View>
      );
    case "detail":
      return (
        <View style={{ gap: space[2] }}>
          <Bar style={{ height: 22, width: "60%" }} />
          <Bar style={{ ...small, width: "80%" }} />
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[4], paddingTop: space[3] }}>
            {list(count).map((index) => (
              <View key={index} style={{ flexBasis: "40%", flexGrow: 1, gap: space[2] }}>
                <Bar style={{ ...small, width: width(index + 3) }} />
                <Bar style={{ ...line, width: width(index) }} />
              </View>
            ))}
          </View>
        </View>
      );
    case "chart":
      return (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
          <View style={{ height: 180, justifyContent: "space-between", width: 32 }}>
            {list(4).map((index) => (
              <Bar key={index} style={{ ...small, width: 32 }} />
            ))}
          </View>
          <View style={{ flex: 1, height: 180, justifyContent: "space-between" }}>
            {list(4).map((index) => (
              <View key={index} style={{ borderTopColor: colors.border.default, borderTopWidth: borderWidth.thin }} />
            ))}
            <Bar style={{ bottom: 0, height: "55%", left: 0, position: "absolute", right: 0 }} />
          </View>
          <View style={{ flexDirection: "row", justifyContent: "space-between", marginLeft: 32 + space[2], width: "100%" }}>
            {list(5).map((index) => (
              <Bar key={index} style={{ ...small, width: 32 }} />
            ))}
          </View>
        </View>
      );
    case "text":
      return (
        <View style={{ gap: space[3] }}>
          {list(count).map((index) => (
            <Bar key={index} style={{ ...line, width: index === count - 1 ? "50%" : width(index + 2) }} />
          ))}
        </View>
      );
    case "code":
      return (
        <View style={{ backgroundColor: colors.bg.surface, borderColor: colors.border.default, borderRadius: radius.md, borderWidth: borderWidth.thin, gap: space[3], padding: space[3] }}>
          {list(count).map((index) => (
            <View key={index} style={{ flexDirection: "row", gap: space[3], paddingLeft: index % 3 === 0 ? 0 : space[5] }}>
              <Bar style={{ ...small, width: 14 }} />
              <Bar style={{ ...small, width: width(index + 1) }} />
            </View>
          ))}
        </View>
      );
    case "chat":
      return (
        <View style={{ gap: space[5] }}>
          {list(count).map((index) => (
            <View key={index} style={{ gap: space[3] }}>
              <View style={{ alignSelf: "flex-end", backgroundColor: colors.bg.raised, borderRadius: radius.lg, padding: space[3], width: "70%" }}>
                <Bar style={{ ...line, alignSelf: "flex-end", width: width(index + 1) }} />
              </View>
              <View style={{ gap: space[2], width: "90%" }}>
                <Bar style={{ ...line, width: width(index + 2) }} />
                <Bar style={{ ...line, width: width(index) }} />
                <Bar style={{ ...line, width: width(index + 3) }} />
              </View>
            </View>
          ))}
        </View>
      );
  }
}

/** The parts on the page, in the order they came: the first of a load speaks, the ones that join it do not. */
const onPage: string[] = [];
const listeners = new Set<() => void>();

function join(id: string): () => void {
  onPage.push(id);
  listeners.forEach((listener) => listener());
  return () => {
    onPage.splice(onPage.indexOf(id), 1);
    listeners.forEach((listener) => listener());
  };
}

function watch(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Placeholders shaped like the content while it loads. */
export function Skeleton({ label, shape = "rows", rows, slow = false, slowText = "Still working..." }: SkeletonProps) {
  const colors = useColors();
  const t = useT();
  const reduce = useReduceMotion();
  const drawn: LoadingShape = shape === "rows" || shape === "table" ? "grouped" : shape;
  const [light] = useState(() => new Animated.Value(0));
  const id = useId();
  // The word goes into a region that is already there, which is what a screen reader reads out.
  useEffect(() => join(id), [id]);
  const speaks = useSyncExternalStore(watch, () => onPage[0]) === id;
  useEffect(() => {
    if (reduce) {
      return undefined;
    }
    const loop = Animated.loop(Animated.timing(light, { toValue: 1, duration: 1800, easing: Easing.inOut(Easing.ease), useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [reduce, light]);
  return (
    <View role="status" aria-live={speaks ? "polite" : "off"} aria-label={label} aria-busy style={{ gap: space[2], minWidth: 0 }}>
      <View style={{ height: 1, overflow: "hidden", position: "absolute", width: 1 }}>{speaks ? <NativeText translate="no">{t("Loading")}</NativeText> : null}</View>
      <LightContext.Provider value={reduce ? null : light}>
        <View accessible={false} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ minWidth: 0 }}>
          <Drawing shape={drawn} count={rows ?? COUNT[drawn]} />
        </View>
      </LightContext.Provider>
      {slow ? (
        <View style={{ alignItems: "center", flexDirection: "row", gap: space[2] }}>
          <View accessible={false} style={{ backgroundColor: colors.status.warningFill, borderRadius: radius.pill, height: 8, width: 8 }} />
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{slowText}</NativeText>
        </View>
      ) : null}
    </View>
  );
}

/** The placeholder of one figure whose label is already there: a bar where the number will be. */
export function FigureBar() {
  const colors = useColors();
  const reduce = useReduceMotion();
  const [light] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (reduce) {
      return undefined;
    }
    const loop = Animated.loop(Animated.timing(light, { toValue: 1, duration: 1800, easing: Easing.inOut(Easing.ease), useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [reduce, light]);
  return (
    <>
      <LightContext.Provider value={reduce ? null : light}>
        <View accessible={false}>
          <Bar style={{ height: scale.md * 0.7, width: scale.md * 3.5 }} />
        </View>
      </LightContext.Provider>
      <View style={{ height: 1, overflow: "hidden", position: "absolute", width: 1 }}>
        <NativeText translate="no" accessibilityElementsHidden={false} style={{ color: colors.text.default }}>
          Loading
        </NativeText>
      </View>
    </>
  );
}

/** A small spinner with a label for screen readers: a control is waiting for its answer. */
export function Spinner({ label }: { label: string }) {
  const colors = useColors();
  return (
    <View role="status" aria-label={label} accessible>
      <SpinnerRing size={16} color={colors.border.strong} />
    </View>
  );
}
