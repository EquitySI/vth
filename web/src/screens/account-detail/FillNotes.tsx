import { useEffect, useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { AccountFill, OpenOrder } from "../../design/contract/connectors";
import { Notice } from "../../design/primitives";
import { amount, filledOf, sideWord } from "./format";
import type { Live } from "./screen";

/** The page follows the account all day: older notices make room, and their rows stay marked New in the table. */
const NOTICES = 3;
const newestNotes = (notes: Live["notes"]): Live["notes"] => [...notes].sort((a, b) => Date.parse(b.fill.at) - Date.parse(a.fill.at)).slice(0, NOTICES);

/** The ids that were among the open orders while the page was open. */
function useSeenOpen(orders: readonly OpenOrder[] | null): ReadonlySet<string> {
  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const ids = (orders ?? []).map((order) => order.client_order_id);
    setSeen((earlier) => (ids.every((id) => earlier.has(id)) ? earlier : new Set([...earlier, ...ids])));
  }, [orders]);
  return seen;
}

/** The notices of the newest fills, the newest first. The order left the open orders only when it was in them and is not
 * any more; one that is still in them says how much of it is filled. */
export function FillNotes({ notes, orders }: { notes: Live["notes"]; orders: ScreenState<OpenOrder[]> }) {
  const { data, fetched_at: readAt } = orders;
  const seen = useSeenOpen(data);
  const textOf = (fill: AccountFill): { part: boolean; text: string } => {
    const what = `${amount(fill.qty)} ${fill.symbol} filled.`;
    const order = data?.find((item) => item.client_order_id === fill.client_order_id);
    // Rows from before the fill do not have it yet.
    if (order && Number(order.filled_qty) > 0 && readAt !== null && Date.parse(readAt) >= Date.parse(fill.at)) {
      return { part: true, text: `${what} The order is still open: ${filledOf(order)} filled.` };
    }
    const left = data !== null && !order && seen.has(fill.client_order_id);
    return { part: false, text: `${what} ${left ? "The order left the open orders, and the balances and the drift were updated." : "The balances and the drift were updated."}` };
  };
  return newestNotes(notes).map(({ fill }) => {
    const { part, text } = textOf(fill);
    const price = fill.price === null ? "" : ` at ${amount(fill.price)}`;
    return (
      <Notice key={fill.fill_id} tone="info" title={`${sideWord(fill.side)} order on ${fill.symbol} ${part ? "partly filled" : "filled"}${price}`}>
        {text}
      </Notice>
    );
  });
}
