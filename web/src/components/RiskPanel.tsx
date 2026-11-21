import { useState } from "react";

/** Risk controls as the user types them (percent fields as percent text). */
export type RiskForm = Record<string, string>;

interface Field {
  key: string;
  label: string;
  hint: string;
  percent?: boolean;
  integer?: boolean;
  options?: string[];
}

const FIELDS: Field[] = [
  { key: "position_mode", label: "Position mode", hint: "Which signs of weight may be held", options: ["", "LONG_ONLY", "SHORT_ONLY", "LONG_SHORT", "LONG_SHORT_BALANCED"] },
  { key: "max_gross_leverage", label: "Max gross leverage", hint: "Sum of absolute weights, 1 = no leverage" },
  { key: "max_asset_weight", label: "Max weight per asset %", hint: "Cap on one symbol", percent: true },
  { key: "stop_loss_pct", label: "Stop loss %", hint: "Exit this far against the entry", percent: true },
  { key: "take_profit_pct", label: "Take profit %", hint: "Exit this far in favour", percent: true },
  { key: "trailing_stop_pct", label: "Trailing stop %", hint: "Exit this far back from the best price", percent: true },
  { key: "atr_stop_mult", label: "ATR stop (multiples)", hint: "Exit this many ATRs back from the best price" },
  { key: "max_holding_bars", label: "Max holding bars", hint: "Time stop", integer: true },
  { key: "stop_cooldown_bars", label: "Cooldown bars after a stop", hint: "Extra bars out of the symbol", integer: true },
  { key: "stop_execution", label: "Stop execution", hint: "INTRABAR fills at the stop, NEXT_BAR at the next fill", options: ["", "INTRABAR", "NEXT_BAR"] },
  { key: "max_portfolio_dd_pct", label: "Halt at drawdown %", hint: "Flatten and stop trading", percent: true },
  { key: "daily_loss_limit_pct", label: "Daily loss limit %", hint: "Flatten and pause for the day", percent: true },
];

/** The risk config object the CLI takes (`--risk`), without empty fields. */
export function riskBody(form: RiskForm): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of FIELDS) {
    const raw = (form[f.key] ?? "").trim();
    if (!raw) continue;
    if (f.options) out[f.key] = raw;
    else if (f.percent) out[f.key] = Number(raw) / 100;
    else if (f.integer) out[f.key] = Math.trunc(Number(raw));
    else out[f.key] = Number(raw);
  }
  return out;
}

export function RiskPanel({ value, onChange }: { value: RiskForm; onChange: (v: RiskForm) => void }) {
  const [open, setOpen] = useState(false);
  const active = Object.keys(riskBody(value)).length;
  return (
    <div>
      <button className="mb-1 flex w-full items-center justify-between text-xs font-medium uppercase text-muted" onClick={() => setOpen(!open)}>
        <span>Risk controls{active ? ` (${active})` : ""}</span>
        <span>{open ? "−" : "+"}</span>
      </button>
      {open && (
        <div className="space-y-2">
          {FIELDS.map((f) => (
            <label key={f.key} className="block text-xs text-muted" title={f.hint}>
              {f.label}
              {f.options ? (
                <select className="input mt-1" value={value[f.key] ?? ""} onChange={(e) => onChange({ ...value, [f.key]: e.target.value })}>
                  {f.options.map((o) => <option key={o} value={o}>{o || "default"}</option>)}
                </select>
              ) : (
                <input
                  className="input mt-1"
                  inputMode="decimal"
                  aria-label={f.label}
                  placeholder="off"
                  value={value[f.key] ?? ""}
                  onChange={(e) => onChange({ ...value, [f.key]: e.target.value.replace(/[^0-9.]/g, "") })}
                />
              )}
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
