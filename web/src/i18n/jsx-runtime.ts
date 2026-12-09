import type { ElementType, Key } from "react";
import { Fragment, jsx as baseJsx, jsxs as baseJsxs } from "react/jsx-runtime";
import { Host } from "./host";

// The app's JSX factory (vite.config.ts): React's own, but an HTML or SVG element, and a fragment, whose texts
// would otherwise reach the page unseen, are drawn through `Host`.

export { Fragment } from "react/jsx-runtime";
// The JSX types of `jsxImportSource: "@lang"` (tsconfig.json): React's own.
export type { JSX } from "react/jsx-runtime";

export function jsx(type: ElementType, props: Record<string, unknown>, key?: Key) {
  return typeof type === "string" || type === Fragment ? baseJsx(Host, { tag: type, props, many: false }, key) : baseJsx(type, props, key);
}

export function jsxs(type: ElementType, props: Record<string, unknown>, key?: Key) {
  return typeof type === "string" || type === Fragment ? baseJsx(Host, { tag: type, props, many: true }, key) : baseJsxs(type, props, key);
}
