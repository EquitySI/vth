import type { MessageKey, Translate } from "../../lib/i18n";

const FIXED: Record<string, MessageKey> = {
  "quantity must be a positive decimal": "connectors.problemQtyPositive",
  "a limit order needs a positive price": "connectors.problemLimitPrice",
};

const BOUNDED: [string, MessageKey][] = [
  ["quantity must be a multiple of ", "connectors.problemQtyStep"],
  ["order value is below the minimum notional ", "connectors.problemNotional"],
  ["quantity is below the minimum ", "connectors.problemQtyMin"],
  ["quantity is above the maximum ", "connectors.problemQtyMax"],
  ["price must be a multiple of ", "connectors.problemPriceTick"],
];

/** The text of a local `checkOrder` problem in the current language; a message it does not know stays as it is. */
export function orderProblem(t: Translate, message: string): string {
  const fixed = FIXED[message];
  if (fixed) return t(fixed);
  for (const [prefix, key] of BOUNDED) {
    if (message.startsWith(prefix)) return t(key, { value: message.slice(prefix.length) });
  }
  return message;
}
