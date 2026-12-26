import { createContext, createElement, useContext, type ElementType, type ReactNode } from "react";
import { StyleSheet, Text, TextInput, type TextStyle } from "react-native";
import { useI18n } from "../../i18n";
import { TextScaleContext } from "../../theme/ThemeProvider";
import { appFieldMin } from "../tokens/tokens";
import { translate } from "./translate";
import type { Lang } from "./lang";

// Every text and every named prop of a primitive is drawn through `Host` (the JSX runtime beside this file), so
// what a control shows is translated here and no primitive or screen has to ask. An element marked translate="no"
// and all inside it is left alone: code, file text, what a person typed. A TextInput's value is never touched.
// The text size a person picked is put on here too, so it reaches every text of the app.

const OffContext = createContext(false);

/** The props that read as words to a person, on the app's own controls and on React Native's. */
export const NAMES = ["accessibilityLabel", "accessibilityHint", "aria-label", "title", "placeholder", "alt"] as const;

type Props = Record<string, unknown>;

function isWord(child: unknown): child is string | number | boolean | null | undefined {
  return child === null || child === undefined || typeof child !== "object";
}

function wordOf(child: unknown): string {
  return typeof child === "string" || typeof child === "number" ? String(child) : "";
}

/** Strings and numbers that stand together are one sentence: "{count} jobs" is looked up whole. Elements keep
 * their places, so changing the language mounts nothing again. */
function inChildren(children: unknown, lang: Lang): unknown {
  if (typeof children === "string") {
    return translate(children, lang);
  }
  if (!Array.isArray(children)) {
    return children;
  }
  const out = [...(children as unknown[])];
  let changed = false;
  let start = 0;
  while (start < out.length) {
    if (!isWord(out[start])) {
      const inner = inChildren(out[start], lang);
      changed ||= inner !== out[start];
      out[start] = inner;
      start += 1;
      continue;
    }
    let end = start;
    while (end < out.length && isWord(out[end])) {
      end += 1;
    }
    const text = out
      .slice(start, end)
      .map(wordOf)
      .join("");
    const next = translate(text, lang);
    if (next !== text) {
      changed = true;
      out.fill("", start, end);
      out[start] = next;
    }
    start = end;
  }
  return changed ? out : children;
}

/** The props of an element with every text in them put into the language. */
export function translated(props: Props, lang: Lang): Props {
  const out: Props = { ...props };
  for (const name of NAMES) {
    const value = out[name];
    if (typeof value === "string") {
      out[name] = translate(value, lang);
    }
  }
  if (out.children !== undefined) {
    out.children = inChildren(out.children, lang);
  }
  return out;
}

/** A style in the person's text size. The text of a field that is typed in stays at `appFieldMin` or more: below it iOS
 * zooms in. */
export function inTextSize(style: TextStyle, scale: number, field: boolean): TextStyle {
  const { fontSize, lineHeight } = style;
  return {
    ...style,
    ...(fontSize === undefined ? {} : { fontSize: Math.max(field ? Math.min(fontSize, appFieldMin) : 0, Math.round(fontSize * scale)) }),
    ...(lineHeight === undefined ? {} : { lineHeight: Math.round(lineHeight * scale) }),
  };
}

export interface HostProps {
  tag: ElementType;
  props: Props;
  /** The children were written one by one in the source (jsxs), so they need no keys. */
  many: boolean;
}

export function Host({ tag, props, many }: HostProps) {
  const { locale } = useI18n();
  const off = useContext(OffContext);
  const scale = useContext(TextScaleContext);
  const leave = props.translate === "no";
  // `translate="no"` is for this factory: the element underneath never sees it.
  const rest: Props = leave ? Object.fromEntries(Object.entries(props).filter(([name]) => name !== "translate")) : props;
  const said = locale === "en" || off || leave ? rest : translated(rest, locale);
  const sized = scale !== 1 && (tag === Text || tag === TextInput) && Boolean(said.style);
  const shown = !sized ? said : { ...said, style: inTextSize(StyleSheet.flatten(said.style as TextStyle) ?? {}, scale, tag === TextInput) };
  const element =
    many && Array.isArray(shown.children)
      ? createElement(tag, shown, ...(shown.children as ReactNode[]))
      : createElement(tag, shown);
  return leave ? createElement(OffContext.Provider, { value: true }, element) : element;
}
