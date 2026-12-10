import type { ElementType, Key } from "react";
import { Fragment, jsxDEV as base } from "react/jsx-dev-runtime";
import { Text, TextInput } from "react-native";
import { Host, NAMES } from "./host";

export { Fragment } from "react/jsx-dev-runtime";
export type { JSX } from "react";

function reads(type: ElementType, props: Record<string, unknown>): boolean {
  if (type === Fragment || typeof type === "string") {
    return false;
  }
  return type === Text || type === TextInput || props.translate === "no" || NAMES.some((name) => typeof props[name] === "string");
}

export function jsxDEV(type: ElementType, props: Record<string, unknown>, key: Key | undefined, many: boolean, source?: unknown, self?: unknown) {
  return reads(type, props)
    ? base(Host, { tag: type, props, many }, key, false, source as never, self)
    : base(type, props, key, many, source as never, self);
}
