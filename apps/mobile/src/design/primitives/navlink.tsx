import type { ReactNode } from "react";
import { Pressable } from "react-native";

// A link that moves inside the app: it carries its address, so it can be copied, and a press only changes the
// address of this one.

export interface NavTarget {
  href: string;
  onPress: () => void;
}

export function NavLink(props: NavTarget & {
  className?: string | undefined;
  /** "page": this address; "true": the place the open address belongs to. */
  current?: boolean | "page" | "true" | undefined;
  label?: string | undefined;
  title?: string | undefined;
  children: ReactNode;
}) {
  return (
    <Pressable
      accessibilityRole="link"
      accessibilityLabel={props.label}
      accessibilityHint={props.title}
      accessibilityState={{ selected: Boolean(props.current) }}
      aria-current={props.current === true ? "page" : props.current || undefined}
      onPress={props.onPress}
    >
      {props.children}
    </Pressable>
  );
}
