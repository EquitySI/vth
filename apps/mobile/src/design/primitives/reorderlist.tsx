import { useRef, useState, type ReactNode } from "react";
import { AccessibilityInfo, Pressable, Text as NativeText, View, type HostInstance } from "react-native";
import { app, borderWidth, radius, space, target } from "../tokens/tokens";
import { useT } from "../i18n";
import { Icon, type IconName } from "./icons";
import { RowSwitch } from "./rowswitch";
import { InkContext, shadow, size as scale, useColors, useDensity, weight as weights } from "./theme";
import { ChangePressable } from "./window";

// A list a person puts in order, on a phone or a tablet: every row has a handle to drag and two buttons to move it by one,
// so the order can be changed without dragging (WCAG 2.5.7). The caller keeps the order; the row that moves stays under the
// finger and the others make room at once.

export interface ReorderItem {
  id: string;
  label: string;
  icon?: IconName | undefined;
  /** This row stays where it is and says why ("Always first"). Only the first rows may be fixed. */
  fixed?: string | undefined;
  /** The row can be switched off in place: a card of a page. */
  shown?: boolean | undefined;
  /** The page of this row is the open one. */
  current?: boolean | undefined;
}

export interface ReorderListProps {
  label: string;
  items: readonly ReorderItem[];
  /** The new order, as ids. */
  onOrder: (ids: string[]) => void;
  /** Pressing a row's name opens it. Left out: the name is only a name. */
  onOpen?: ((id: string) => void) | undefined;
  onShown?: ((id: string, shown: boolean) => void) | undefined;
  /** Two parts: the first `at` rows are under `above`, the rest under `below`. */
  split?: { at: number; above: string; below: string } | undefined;
  /** Drawn as it looks while this row is dragged. */
  dragged?: string | undefined;
}

/** `ids` with the one at `from` put at `to`. */
export function movedIn<T>(ids: readonly T[], from: number, to: number): T[] {
  const next = [...ids];
  const [taken] = next.splice(from, 1);
  if (taken !== undefined) {
    next.splice(to, 0, taken);
  }
  return next;
}

type Way = "up" | "down";

/** Where a row is in the list, from its top. */
interface Box {
  y: number;
  height: number;
}

interface HandleProps {
  id: string;
  /** The finger came down, moved or left; `y` is where it is in the window. */
  onHold: (y: number) => void;
  onDrag: (y: number) => void;
  onDrop: () => void;
}

/** For a finger only: the two buttons beside it do the same for everyone else. */
function Handle({ id, onHold, onDrag, onDrop }: HandleProps) {
  return (
    <View
      testID={`drag-${id}`}
      accessible={false}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      onStartShouldSetResponder={() => true}
      onResponderGrant={(event) => {
        onHold(event.nativeEvent.pageY);
        // The sheet must not scroll under a finger that drags: its native scroll stays off until the finger leaves.
        return true;
      }}
      onResponderTerminationRequest={() => false}
      onResponderMove={(event) => onDrag(event.nativeEvent.pageY)}
      onResponderRelease={onDrop}
      onResponderTerminate={onDrop}
      style={{ alignItems: "center", height: target.touch, justifyContent: "center", width: target.touch }}
    >
      <Icon name="menu" size={20} />
    </View>
  );
}

export function ReorderList({ label, items, onOrder, onOpen, onShown, split, dragged }: ReorderListProps) {
  const colors = useColors();
  const { rowMin, rowPad } = useDensity();
  const t = useT();
  const [boxes, setBoxes] = useState<Readonly<Record<string, Box>>>({});
  const [drag, setDrag] = useState<{ id: string; from: Box; start: number; moved: number } | null>(null);
  const buttons = useRef(new Map<string, HostInstance | null>());
  const first = items.filter((item) => item.fixed !== undefined).length;
  const held = drag?.id ?? dragged;

  const put = (id: string, to: number): number | null => {
    const from = items.findIndex((item) => item.id === id);
    const at = Math.min(items.length - 1, Math.max(first, to));
    if (from === -1 || from === at) {
      return null;
    }
    onOrder(movedIn(items.map((item) => item.id), from, at));
    const part = split ? t(at < split.at ? split.above : split.below) : null;
    const place = t("{}: {} of {}", items[from]?.label ?? "", String(at + 1), String(items.length));
    AccessibilityInfo.announceForAccessibility(part ? `${place}, ${part}` : place);
    return at;
  };

  const step = (id: string, way: Way, at: number) => {
    const now = put(id, way === "up" ? at - 1 : at + 1);
    if (now === null) {
      return;
    }
    // The button that moved a row keeps the reader's focus after the row has moved, or its twin does when the row met the
    // end.
    const stuck = way === "up" ? now <= first : now === items.length - 1;
    const button = buttons.current.get(`${id} ${stuck ? (way === "up" ? "down" : "up") : way}`);
    if (button) {
      AccessibilityInfo.sendAccessibilityEvent(button, "focus");
    }
  };

  const dragTo = (id: string, y: number) => {
    if (drag?.id !== id) {
      return;
    }
    const moved = y - drag.start;
    setDrag({ ...drag, moved });
    const finger = drag.from.y + drag.from.height / 2 + moved;
    const over = items.findIndex((item) => {
      const box = boxes[item.id];
      return item.id !== id && box !== undefined && finger >= box.y && finger < box.y + box.height;
    });
    if (over !== -1) {
      put(id, over);
    }
  };

  /** The dragged row's own shift, so it stays under the finger whatever place it has in the list by now. */
  const shiftOf = (id: string): number => {
    const box = boxes[id];
    return drag?.id === id && box ? drag.from.y + drag.moved - box.y : 0;
  };

  const move = (item: ReorderItem, way: Way, at: number) => {
    const off = way === "up" ? at <= first : at === items.length - 1;
    return (
      <ChangePressable
        changes
        ref={(node) => {
          buttons.current.set(`${item.id} ${way}`, node);
        }}
        accessibilityRole="button"
        accessibilityLabel={t(way === "up" ? "Move {} up" : "Move {} down", item.label)}
        accessibilityState={{ disabled: off }}
        disabled={off}
        onPress={() => step(item.id, way, at)}
        style={({ pressed }) => ({
          alignItems: "center",
          backgroundColor: pressed ? colors.app.fill : "transparent",
          borderRadius: radius.pill,
          height: target.touch,
          justifyContent: "center",
          opacity: off ? 0.5 : 1,
          width: target.touch,
        })}
      >
        <Icon name={way === "up" ? "chevronUp" : "chevronDown"} size={20} />
      </ChangePressable>
    );
  };

  const row = (item: ReorderItem, at: number): ReactNode => {
    const up = held === item.id;
    // The caption is the page showing between two cards: the rows beside it get the card's round corners.
    const opens = at === 0 || at === split?.at;
    const closes = at === items.length - 1 || at + 1 === split?.at;
    const name = (
      <>
        {item.icon ? <Icon name={item.icon} size={22} /> : null}
        <View style={{ flexShrink: 1, minWidth: 0 }}>
          <NativeText
            style={{ color: item.shown === false ? colors.text.muted : colors.text.default, fontSize: app.rowTitle, fontWeight: item.current ? weights.bold : weights.medium }}
          >
            {item.label}
          </NativeText>
          {item.fixed ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{item.fixed}</NativeText> : null}
        </View>
      </>
    );
    const frame = {
      alignItems: "center",
      flex: 1,
      flexDirection: "row",
      gap: space[4],
      minHeight: rowMin,
      minWidth: 0,
      paddingBottom: rowPad,
      paddingLeft: space[5],
      paddingRight: space[2],
      paddingTop: rowPad,
    } as const;
    return (
      <View
        key={item.id}
        testID={`row-${item.id}`}
        onLayout={(event) => {
          const { y, height } = event.nativeEvent.layout;
          setBoxes((before) => ({ ...before, [item.id]: { y, height } }));
        }}
        style={{
          alignItems: "center",
          backgroundColor: up ? colors.app.fill : colors.app.card,
          borderBottomLeftRadius: closes || up ? app.cardRadius : 0,
          borderBottomRightRadius: closes || up ? app.cardRadius : 0,
          borderTopLeftRadius: opens || up ? app.cardRadius : 0,
          borderTopRightRadius: opens || up ? app.cardRadius : 0,
          flexDirection: "row",
          minWidth: 0,
          paddingRight: space[1],
          transform: [{ translateY: shiftOf(item.id) }],
          zIndex: up ? 1 : 0,
          ...(up ? shadow.popover : {}),
        }}
      >
        {opens || up ? null : <View accessible={false} style={{ backgroundColor: colors.app.line, height: borderWidth.thin, left: space[5], position: "absolute", right: 0, top: 0 }} />}
        <InkContext.Provider value={item.shown === false ? colors.text.muted : colors.text.default}>
          {onOpen ? (
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ selected: item.current ?? false }}
              aria-current={item.current ? "page" : undefined}
              onPress={() => onOpen(item.id)}
              style={frame}
            >
              {name}
            </Pressable>
          ) : (
            <View style={frame}>{name}</View>
          )}
        </InkContext.Provider>
        {onShown && item.shown !== undefined ? <RowSwitch label={t("Show {}", item.label)} checked={item.shown} onChange={(on) => onShown(item.id, on)} /> : null}
        {item.fixed === undefined ? (
          <InkContext.Provider value={colors.text.muted}>
            {move(item, "up", at)}
            {move(item, "down", at)}
            <Handle
              id={item.id}
              onHold={(start) => {
                const from = boxes[item.id];
                if (from) {
                  setDrag({ id: item.id, from, start, moved: 0 });
                }
              }}
              onDrag={(y) => dragTo(item.id, y)}
              onDrop={() => setDrag(null)}
            />
          </InkContext.Provider>
        ) : null}
      </View>
    );
  };

  const caption = (text: string) => (
    <NativeText
      key={text}
      style={{ color: colors.text.muted, fontSize: scale.sm, fontWeight: weights.medium, paddingBottom: space[2], paddingHorizontal: space[5], paddingTop: space[3] }}
    >
      {text}
    </NativeText>
  );
  const rows = items.map(row);
  return (
    <View accessibilityRole="list" accessibilityLabel={label} style={{ minWidth: 0 }}>
      {split ? [caption(split.above), ...rows.slice(0, split.at), caption(split.below), ...rows.slice(split.at)] : rows}
    </View>
  );
}
