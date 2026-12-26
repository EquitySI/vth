import { Children, createElement, isValidElement, type ReactNode } from "react";
import { Platform, Text, type TextProps } from "react-native";
import { useT, type Translate } from "../i18n";

// iOS reads a view inside a line of text, such as a status dot or a badge, as one placeholder character, so the line
// loses its status. These are the words of such a line for the screen reader, in the order and the language it shows.

/** A component of a screen that draws one word says which one, as `words` on the component. */
type Worded = { words?: (props: never) => string };

/** The words of a node, or null when a part of it is not known here. `asItIs`: its bare strings are not translated. */
function wordsOf(node: ReactNode, t: Translate, asItIs = false): string[] | null {
  const found: string[] = [];
  for (const part of Children.toArray(node)) {
    if (!isValidElement<{ label?: unknown; items?: unknown; separator?: string; children?: ReactNode }>(part)) {
      found.push(asItIs ? String(part) : t(String(part)));
      continue;
    }
    const { label, items, separator, children } = part.props;
    const words = (part.type as Worded).words;
    const inner = words ? words(part.props as never) : ((items ?? label ?? children) as ReactNode);
    // A bare string among `items` is drawn as it is: the translation does not reach it, so the name says the same.
    const read = inner === undefined ? null : wordsOf(inner, t, !words && items !== undefined);
    if (read === null) {
      return null;
    }
    // "Next:" and its time are one thing: their own separator is a space.
    found.push(...(separator === undefined ? read : [read.join(separator)]));
  }
  return found.map((word) => word.trim()).filter((word) => word !== "");
}

/** A muted line of a row. On iOS it carries its words as the screen reader's name; a line that is one text is read as
 * it stands. */
export function RowLine({ children: line, ...rest }: Omit<TextProps, "accessibilityLabel">) {
  const t = useT();
  const name = Platform.OS === "ios" && typeof line !== "string" ? wordsOf(line, t)?.join(", ") : undefined;
  // Not as JSX: the JSX of this app would translate the finished name once more, as a whole.
  return name ? createElement(Text, { ...rest, accessibilityLabel: name }, line) : <Text {...rest}>{line}</Text>;
}
