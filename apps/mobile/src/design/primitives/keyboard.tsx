import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Keyboard, Platform, View, useWindowDimensions, type KeyboardMetrics, type ViewInstance, type ViewProps } from "react-native";

// A page with a text box at its bottom. It gives up the part of itself that the open keyboard covers, so the box stays
// above the keyboard. The part is measured in the window: what lies above and below the page (a header, the tab bar)
// is not known here.

/** iOS says where the keyboard is going to be, Android where it is. */
const eventsOf = (os: string) =>
  os === "ios"
    ? ({ move: "keyboardWillChangeFrame", hide: "keyboardWillHide" } as const)
    : ({ move: "keyboardDidShow", hide: "keyboardDidHide" } as const);

export function KeyboardRoom({ style, children, ...rest }: ViewProps & { children: ReactNode }) {
  const box = useRef<ViewInstance>(null);
  const keyboard = useRef<KeyboardMetrics | null>(null);
  const window = useWindowDimensions();
  const [room, setRoom] = useState(0);

  const measure = useCallback(() => {
    const open = keyboard.current;
    // An iPad's floating keyboard is narrower than the window and lies over the page like a sheet of its own. Android
    // is not asked: it rounds the keyboard's width, so a full one can be a hair narrower than the window.
    if (!open || (Platform.OS === "ios" && open.width < window.width)) {
      setRoom(0);
      return;
    }
    box.current?.measureInWindow((_x, y, _width, height) => {
      setRoom(keyboard.current ? Math.max(0, y + height - keyboard.current.screenY) : 0);
    });
  }, [window.width]);

  useEffect(() => {
    keyboard.current = Keyboard.isVisible() ? (Keyboard.metrics() ?? null) : null;
    measure();
    const events = eventsOf(Platform.OS);
    const moved = Keyboard.addListener(events.move, (event) => {
      keyboard.current = event.endCoordinates;
      measure();
    });
    const hidden = Keyboard.addListener(events.hide, () => {
      keyboard.current = null;
      measure();
    });
    return () => {
      moved.remove();
      hidden.remove();
    };
  }, [measure]);

  return (
    <View ref={box} testID="keyboard-room" {...rest} onLayout={measure} style={[style, { paddingBottom: room }]}>
      {children}
    </View>
  );
}
