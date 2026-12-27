import type { ElementType, Key } from "react";
import { Fragment, jsx as baseJsx, jsxs as baseJsxs } from "react/jsx-runtime";
import { Text, TextInput } from "react-native";
import { Host, NAMES } from "./host";

// The app's JSX factory (babel.config.js and tsconfig.json): React's own, but a Text, a TextInput and any element that
// carries a name for a screen reader or a placeholder, whose words would otherwise reach the screen unseen, are drawn
// through `Host`. `Text` and `TextInput` are read when an element is made, not when this file loads, because React
// Native is loading while its own files ask for this runtime. An element that names itself only at times is drawn through
// `Host` at all times: another type of element would build what is in it again when its name comes or goes.

export { Fragment } from "react/jsx-runtime";
export type { JSX } from "react";

function reads(type: ElementType, props: Record<string, unknown>): boolean {
  if (type === Fragment || typeof type === "string") {
    return false;
  }
  return type === Text || type === TextInput || props.translate === "no" || NAMES.some((name) => name in props);
}

export function jsx(type: ElementType, props: Record<string, unknown>, key?: Key) {
  return reads(type, props) ? baseJsx(Host, { tag: type, props, many: false }, key) : baseJsx(type, props, key);
}

export function jsxs(type: ElementType, props: Record<string, unknown>, key?: Key) {
  return reads(type, props) ? baseJsx(Host, { tag: type, props, many: true }, key) : baseJsxs(type, props, key);
}
