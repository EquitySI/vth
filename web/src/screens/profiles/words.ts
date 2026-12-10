// What the profiles do not model (Spec 07 sections 1 and 5).

const NBSP = "\u00a0";

/** What every profile leaves out (Spec 07 section 1). */
export const GENERAL_LIMITS: readonly string[] = [
  "Spot profiles: no settlement delay, margin call or liquidation; the account can always sell what it holds.",
  "Funding rates and borrow cost: a short position is free to hold, so results with shorts are optimistic.",
  "Spot profiles: no tax is charged.",
  "Daily price limits, trading halts and auctions: fills use bar prices only.",
  "Order book depth: slippage is a flat number of basis points and a volume cap limits the size.",
];

/** What a built-in profile does not model besides that (Spec 07 section 5). */
const NOT_MODELLED: Record<string, readonly string[]> = {
  binance_spot: [],
  binance_perp: [
    "Funding payments, margin calls and liquidation, and the gap between the mark price and the last price.",
    `Leverage 3 stands in for the margin requirement: a perpetual contract with no funding.`,
  ],
  vn_stock_hose: [
    `T+2 settlement, the 0.1${NBSP}% tax on sales, the 7${NBSP}% daily price band (up or down) and margin.`,
    "Fees are the broker commission only.",
  ],
  vn_stock_hnx: [
    `T+2 settlement, the 0.1${NBSP}% tax on sales, the 10${NBSP}% daily price band (up or down) and margin.`,
    "Fees are the broker commission only.",
  ],
  vn_stock_upcom: [`T+2 settlement, the 0.1${NBSP}% tax on sales, the 15${NBSP}% daily price band (up or down) and margin.`],
  vn_futures_vn30: [
    `Initial and maintenance margin, daily settlement and the 7${NBSP}% price band.`,
    "There is no contract multiplier: prices are downloaded scaled by 100,000 VND per index point, so a price is the value of one contract and a quantity is a number of contracts.",
    "Leverage 5 stands in for the margin requirement.",
  ],
};

/** The limits of one profile: its own, when it is a built-in one, then the ones every profile has. */
export function limitsOf(id: string): { own: readonly string[]; general: readonly string[] } {
  return { own: NOT_MODELLED[id] ?? [], general: GENERAL_LIMITS };
}
