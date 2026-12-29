// What the profiles do not model (Spec 07 sections 1 and 5).

/** What every profile leaves out (Spec 07 section 1). */
export const GENERAL_LIMITS: readonly string[] = [
  "Spot profiles: no settlement delay, margin call or liquidation; the account can always sell what it holds.",
  "Funding rates and borrow cost: a short position is free to hold, so results with shorts are optimistic.",
  "Spot profiles: no tax is charged.",
  "Daily price limits, trading halts and auctions: fills use bar prices only.",
  "Order book depth: slippage is a flat number of basis points and a volume cap limits the size.",
];

/** What a built-in profile does not model besides that (Spec 07 section 5). The page of a plugin says it for the profile it brings. */
const NOT_MODELLED: Record<string, readonly string[]> = {
  binance_spot: [],
};

/** The limits of one profile: its own, when it is a built-in one, then the ones every profile has. */
export function limitsOf(id: string): { own: readonly string[]; general: readonly string[] } {
  return { own: NOT_MODELLED[id] ?? [], general: GENERAL_LIMITS };
}
