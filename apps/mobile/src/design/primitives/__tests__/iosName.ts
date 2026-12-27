import type { screen } from "@testing-library/react-native";

type Element = ReturnType<typeof screen.getByText>;

/** The name iOS gives a row, as React Native builds it: the names of the parts one after another; a text is its own
 * name or its words, and a view inside a text is one placeholder character. */
export function iosName(node: Element | string, inText = false): string {
  if (typeof node === "string") {
    return node;
  }
  const own = node.props.accessibilityLabel as string | undefined;
  const text = String(node.type) === "Text";
  if (inText && !text) {
    return "\uFFFC";
  }
  if (own && !node.props.accessible) {
    return own;
  }
  const parts = node.children.map((child) => iosName(child as Element | string, text));
  return text ? parts.join("") : parts.filter(Boolean).join(", ");
}

/** The name Android gives a row, as React Native builds it: a label is the name of all that is in it, and a view inside a text is
 * one placeholder character of the text and, with its own words, the part after it. */
export function androidName(row: Element): string {
  return row.children.flatMap((child) => androidParts(child as Element | string, false)).join(", ");
}

function androidParts(node: Element | string, inText: boolean): string[] {
  if (typeof node === "string") {
    return inText ? [] : [node];
  }
  if (node.props.accessibilityLabel && !node.props.accessible) {
    return [String(node.props.accessibilityLabel)];
  }
  const text = String(node.type) === "Text";
  const nested = node.children.flatMap((child) => androidParts(child as Element | string, inText || text));
  return text && !inText ? [drawn(node), ...nested] : nested;
}

const drawn = (text: Element): string =>
  text.children.map((child) => (typeof child === "string" ? child : String(child.type) === "Text" ? drawn(child as Element) : "\uFFFC")).join("");
