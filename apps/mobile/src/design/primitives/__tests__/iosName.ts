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
