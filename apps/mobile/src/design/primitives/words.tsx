import { Children, Fragment, type ReactNode } from "react";
import { Text, type TextProps } from "./text";

/** Where a prop takes a node and a screen gives it plain words: the words go into a Text, as a React Native View
 * takes no bare string. Consecutive strings and numbers share one Text; other nodes stay as they are. */
export function AsText({ children, tone, size, align }: { children: ReactNode; tone?: TextProps["tone"]; size?: TextProps["size"]; align?: TextProps["align"] }) {
  const parts = Children.toArray(children);
  const runs: ReactNode[][] = [];
  const kinds: boolean[] = [];
  for (const part of parts) {
    const plain = typeof part === "string" || typeof part === "number";
    const last = runs[runs.length - 1];
    if (plain && last && kinds[kinds.length - 1]) {
      last.push(part);
    } else {
      runs.push([part]);
      kinds.push(plain);
    }
  }
  return (
    <>
      {runs.map((run, at) =>
        kinds[at] ? (
          <Text key={at} tone={tone} size={size} align={align}>
            {run}
          </Text>
        ) : (
          <Fragment key={at}>{run}</Fragment>
        ),
      )}
    </>
  );
}
