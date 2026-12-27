import { useState, type ReactNode } from "react";
import { Pressable, Text as NativeText } from "react-native";
import { borderWidth, radius, space, target } from "../tokens/tokens";
import { SCRIM, shadow, size as scale, useColors } from "./theme";
import { AppWindow, WindowPanel } from "./window";

// A word or a figure that can be asked what it means: a long press over it, or a press, shows the explanation, and
// a press elsewhere or the back button puts it away. A screen reader hears the explanation as the description of the
// button, shown or not.

export interface HintButtonProps {
  /** The explanation, a sentence a line: the definition, then why there is no value. */
  lines: readonly string[];
  /** What the button shows; it is the button's accessible name. */
  children?: ReactNode;
  /** The accessible name of a button that shows nothing of its own, laid over a figure. */
  label?: string | undefined;
  /** Kept for the screens of the web, which style the button; the app draws it itself. */
  className?: string | undefined;
  /** A press does this as well (a column header that sorts). */
  onPress?: (() => void) | undefined;
}

export function HintButton({ lines, children, label, onPress }: HintButtonProps) {
  const colors = useColors();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={label}
        accessibilityHint={lines.join(". ")}
        onPress={() => {
          setOpen(true);
          onPress?.();
        }}
        onLongPress={() => setOpen(true)}
        style={{ alignItems: "center", flexDirection: "row", minHeight: target.touch }}
      >
        {typeof children === "string" ? <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>{children}</NativeText> : children}
      </Pressable>
      {open ? (
        <AppWindow motion="fade" onRequestClose={() => setOpen(false)}>
          <Pressable accessible={false} onPress={() => setOpen(false)} style={{ alignItems: "center", backgroundColor: SCRIM, flex: 1, justifyContent: "center", padding: space[5] }}>
            <WindowPanel
              accessibilityRole="alert"
              style={{ backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: radius.lg, borderWidth: borderWidth.thin, gap: space[1], maxWidth: 360, padding: space[4], ...shadow.popover }}
            >
              {lines.map((line) => (
                <NativeText key={line} style={{ color: colors.text.default, fontSize: scale.md }}>
                  {line}
                </NativeText>
              ))}
            </WindowPanel>
          </Pressable>
        </AppWindow>
      ) : null}
    </>
  );
}
