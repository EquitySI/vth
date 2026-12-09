import type { ElementType, Key } from "react";
import { Fragment, jsxDEV as base } from "react/jsx-dev-runtime";
import { Host } from "./host";

export { Fragment } from "react/jsx-dev-runtime";
// The JSX types of `jsxImportSource: "@lang"` (tsconfig.json): React's own.
export type { JSX } from "react/jsx-dev-runtime";

export function jsxDEV(type: ElementType, props: Record<string, unknown>, key: Key | undefined, many: boolean, source?: unknown, self?: unknown) {
  return typeof type === "string" || type === Fragment
    ? base(Host, { tag: type, props, many }, key, false, source as never, self)
    : base(type, props, key, many, source as never, self);
}
