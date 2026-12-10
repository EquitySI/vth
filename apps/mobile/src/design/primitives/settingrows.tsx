import { useEffect, useRef, type ReactNode } from "react";
import { Pressable, ScrollView, Text as NativeText, View, type HostInstance } from "react-native";
import { app, borderWidth, radius, space, target } from "../tokens/tokens";
import { useScrollTo } from "./layout";
import { size as scale, useColors, weight as weights } from "./theme";
import { AsText } from "./words";

/** The sections of the open page, each with the way to bring it into view. */
const sections = new Map<string, () => void>();

/** The sections of a page. A press scrolls to the section of the same page and tells the screen. */
export function SectionLinks({
  label,
  items,
  current,
  onPick,
}: {
  label: string;
  items: readonly { id: string; label: string }[];
  current: string | null;
  onPick: (id: string) => void;
}) {
  const colors = useColors();
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} accessibilityRole="menu" accessibilityLabel={label} contentContainerStyle={{ gap: space[2] }}>
      {items.map((item) => (
        <Pressable
          key={item.id}
          accessibilityRole="link"
          accessibilityState={{ selected: item.id === current }}
          onPress={() => {
            sections.get(item.id)?.();
            onPick(item.id);
          }}
          style={{ backgroundColor: item.id === current ? colors.app.fill : "transparent", borderRadius: radius.pill, justifyContent: "center", minHeight: target.touch, paddingHorizontal: space[4] }}
        >
          <NativeText style={{ color: item.id === current ? colors.text.default : colors.text.muted, fontSize: scale.md, fontWeight: weights.medium }}>{item.label}</NativeText>
        </Pressable>
      ))}
    </ScrollView>
  );
}

/** One section under its heading. `current` (the address names it) scrolls to it when the page opens. */
export function SettingSection({
  id,
  title,
  note,
  current = false,
  children,
}: {
  id: string;
  title: string;
  /** A short line beside the heading. */
  note?: string | undefined;
  current?: boolean | undefined;
  children: ReactNode;
}) {
  const colors = useColors();
  const ref = useRef<HostInstance>(null);
  const scrollTo = useScrollTo();
  useEffect(() => {
    const bring = () => scrollTo(ref.current);
    sections.set(id, bring);
    return () => {
      if (sections.get(id) === bring) {
        sections.delete(id);
      }
    };
  }, [id, scrollTo]);
  useEffect(() => {
    if (current) {
      scrollTo(ref.current);
    }
  }, [current, scrollTo]);
  return (
    <View ref={ref} style={{ gap: space[2], minWidth: 0 }}>
      <View style={{ alignItems: "baseline", flexDirection: "row", flexWrap: "wrap", gap: space[3], paddingHorizontal: space[5] }}>
        <NativeText accessibilityRole="header" style={{ color: colors.text.muted, fontSize: app.section, fontWeight: weights.medium }}>
          {title}
        </NativeText>
        {note ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{note}</NativeText> : null}
      </View>
      {children}
    </View>
  );
}

export function SettingList({ children }: { children: ReactNode }) {
  const colors = useColors();
  return <View style={{ backgroundColor: colors.app.card, borderRadius: app.cardRadius, minWidth: 0, overflow: "hidden" }}>{children}</View>;
}

export function SettingRow({ label, hint, children }: { label: string; hint?: string | undefined; children: ReactNode }) {
  const colors = useColors();
  return (
    <View style={{ borderTopColor: colors.app.line, borderTopWidth: borderWidth.thin, gap: space[2], padding: space[4] }}>
      <View style={{ gap: 2 }}>
        <NativeText style={{ color: colors.text.default, fontSize: scale.md, fontWeight: weights.medium }}>{label}</NativeText>
        {hint ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{hint}</NativeText> : null}
      </View>
      <View style={{ minWidth: 0 }}>
        <AsText>{children}</AsText>
      </View>
    </View>
  );
}

/** For a field whose name the row or the column already shows: its own label stays for a screen reader and
 * is not drawn. */
export function BareField({ children, fixed = false }: { children: ReactNode; fixed?: boolean | undefined }) {
  return <View style={{ alignSelf: fixed ? "flex-start" : "stretch", minWidth: 0 }}>{children}</View>;
}
