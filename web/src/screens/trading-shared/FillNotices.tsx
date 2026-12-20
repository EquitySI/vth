import { useState } from "react";
import { Notice, Stack } from "../../design/primitives";
import type { FillNote } from "./changes";
import { amount, sideWord } from "./words";

// The fill notice: an order that filled more since its account was last read says so once, above the rows it marked.
// It stays until it is dismissed or the account is read again; a later fill of the same order says so again.

const noteKey = (fill: FillNote): string => `${fill.key}|${fill.filled}`;

export function fillTitle(fill: FillNote): string {
  const order = `${sideWord(fill.side)} order on ${fill.symbol}`;
  return fill.price === null ? `${order} filled` : `${order} filled at ${amount(fill.price)}`;
}

export function fillText(fill: FillNote): string {
  const done = `${amount(fill.filled)} of ${amount(fill.qty)} filled on ${fill.account}.`;
  return fill.status === "FILLED" ? `${done} The order left the open orders.` : `${done} The rest stays on the book.`;
}

export function FillNotices({ fills }: { fills: readonly FillNote[] }) {
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(new Set());
  const shown = fills.filter((fill) => !dismissed.has(noteKey(fill)));
  if (shown.length === 0) {
    return null;
  }
  return (
    <Stack gap={2}>
      {shown.map((fill) => (
        <Notice
          key={noteKey(fill)}
          tone="info"
          title={fillTitle(fill)}
          action={{ label: "Dismiss", onPress: () => setDismissed((current) => new Set([...current, noteKey(fill)])) }}
        >
          {fillText(fill)}
        </Notice>
      ))}
    </Stack>
  );
}
