import { BACKTEST_SLIPPAGE_BPS, type ProfileFields, type ProfileRow } from "../../design/contract/profiles";
import { EMPTY } from "../shared/format";
import { NBSP, formatBps, formatBpsAsPercent, formatPlain, withUnit } from "./format";
import { COST_NOTIONAL, KIND_WORDS, costNotional, roundTrip } from "./model";

// The rules a backtest runs under, as short labelled values: the groups of the rules sheet and the rows of the
// comparison. One formatter per rule, so the two never disagree.

const fee = (bps: number) => `${formatBps(bps)} (${formatBpsAsPercent(bps)})`;
const shorting = (p: ProfileFields) => (p.allow_short ? "Allowed, no borrow cost" : "Not allowed");
const leverage = (p: ProfileFields) =>
  p.max_leverage > 1 ? `${formatPlain(p.max_leverage)}× equity, no interest or liquidation` : "1×, no borrowing";
const smallestValue = (p: ProfileFields) => (p.min_notional > 0 ? withUnit(p.min_notional, p.currency) : "None");
const priceStep = (p: ProfileFields) => (p.tick_size === null ? "None set" : `${formatPlain(p.tick_size)}, information only`);
/** T+n of a stock profile; "-" for the other kinds, never 0. */
export const settlementText = (days: number | null) => (days === null ? EMPTY : `T+${days}`);
/** Said wherever a round trip is worked out. */
export const SLIPPAGE_SOURCE = `backtest slippage, ${BACKTEST_SLIPPAGE_BPS} bps`;

/** On 10,000 the total of a round trip is the same number in basis points of the trade, in any currency. */
const roundTripShare = (p: ProfileFields) => formatBpsAsPercent(roundTrip(p, COST_NOTIONAL).total);

/** "30 USDT (0.30 %)": the round trip on the example trade of the account currency. */
export function roundTripText(p: ProfileFields): string {
  const cost = roundTrip(p, costNotional(p.currency));
  return `${withUnit(cost.total, p.currency)} (${roundTripShare(p)})`;
}

export interface RuleRow {
  label: string;
  value: string;
  mono?: boolean;
  strong?: boolean;
}

export interface RuleGroup {
  title: "Market" | "Orders" | "Costs" | "Shorting and leverage" | "File";
  rows: RuleRow[];
}

/** The groups of rules of a profile that loads. `row` adds what the list knows besides the file's rules. */
export function ruleGroups(p: ProfileFields, row?: Pick<ProfileRow, "kind" | "settlement_days">): RuleGroup[] {
  const notional = costNotional(p.currency);
  const cost = roundTrip(p, notional);
  return [
    {
      title: "Market",
      rows: [
        ...(row
          ? [
              { label: "Kind", value: KIND_WORDS[row.kind] },
              {
                label: "Settlement",
                value: row.settlement_days === null ? EMPTY : `${settlementText(row.settlement_days)} trading days`,
              },
            ]
          : []),
        { label: "Currency", value: p.currency },
        { label: "Time zone", value: p.timezone },
      ],
    },
    {
      title: "Orders",
      rows: [
        { label: "Quantity step", value: formatPlain(p.lot_size) },
        { label: "Smallest order", value: formatPlain(p.min_qty) },
        {
          label: "Smallest value",
          value: p.min_notional > 0 ? `${smallestValue(p)}; smaller is dropped, exits are not` : "None",
        },
        { label: "Price step", value: priceStep(p) },
      ],
    },
    {
      title: "Costs",
      rows: [
        { label: `Round trip on ${formatPlain(notional)}${NBSP}${p.currency}`, value: roundTripText(p), strong: true },
        { label: "Of which", value: `fees ${formatPlain(cost.fees)} + slippage ${formatPlain(cost.slippage)} (${SLIPPAGE_SOURCE})` },
        { label: "Taker fee", value: fee(p.taker_fee_bps) },
        {
          label: "Maker fee",
          value: p.maker_fee_bps === p.taker_fee_bps ? "The same" : `${fee(p.maker_fee_bps)}, not simulated`,
        },
        { label: "Paid in", value: p.currency },
      ],
    },
    {
      title: "Shorting and leverage",
      rows: [
        { label: "Short selling", value: shorting(p) },
        { label: "Max leverage", value: leverage(p) },
      ],
    },
  ];
}

export function fileGroup(row: ProfileRow): RuleGroup {
  return {
    title: "File",
    rows: [
      { label: "Name", value: row.file, mono: true },
      { label: "Source", value: row.builtin ? "Built into vth" : "Your profiles folder" },
      ...(row.profile_hash ? [{ label: "Profile hash", value: row.profile_hash, mono: true }] : []),
    ],
  };
}

export interface Difference {
  label: string;
  values: string[];
  differs: boolean;
}

type Rule = [label: string, value: (p: ProfileFields, row: ProfileRow) => string];

const COMPARED: Rule[] = [
  ["Kind", (_p, row) => KIND_WORDS[row.kind]],
  ["Currency", (p) => p.currency],
  ["Taker fee", (p) => formatBps(p.taker_fee_bps)],
  ["Maker fee", (p) => formatBps(p.maker_fee_bps)],
  // A share of the trade, not an amount, so profiles in different currencies compare.
  ["Round trip", roundTripShare],
  ["Short selling", (p) => (p.allow_short ? "Allowed" : "Not allowed")],
  ["Max leverage", (p) => `${formatPlain(p.max_leverage)}×`],
  ["Quantity step", (p) => formatPlain(p.lot_size)],
  ["Smallest order", (p) => formatPlain(p.min_qty)],
  ["Smallest value", smallestValue],
  ["Price step", (p) => (p.tick_size === null ? "None" : formatPlain(p.tick_size))],
  ["Settlement", (_p, row) => settlementText(row.settlement_days)],
  ["Time zone", (p) => p.timezone],
  ["File", (_p, row) => (row.builtin ? "Built-in" : "Custom")],
];

/** The picked profiles rule by rule; a rule differs when not every column reads the same. A profile whose file
 * does not load has no rules: it reads "-" and takes no part in the comparison. */
export function differences(rows: readonly ProfileRow[]): Difference[] {
  return COMPARED.map(([label, value]) => {
    const values = rows.map((row) => (row.profile && row.valid ? value(row.profile, row) : EMPTY));
    const read = values.filter((_text, index) => rows[index]?.valid);
    return { label, values, differs: new Set(read).size > 1 };
  });
}
