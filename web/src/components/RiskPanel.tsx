import { useState } from "react";
import { useI18n, type MessageKey } from "../lib/i18n";

/** Risk controls as the user types them (percent fields as percent text). */
export type RiskForm = Record<string, string>;

interface Field {
  key: string;
  percent?: boolean;
  integer?: boolean;
  options?: string[];
}

const FIELDS: Field[] = [
  { key: "position_mode", options: ["", "LONG_ONLY", "SHORT_ONLY", "LONG_SHORT", "LONG_SHORT_BALANCED"] },
  { key: "max_gross_leverage" },
  { key: "max_asset_weight", percent: true },
  { key: "stop_loss_pct", percent: true },
  { key: "take_profit_pct", percent: true },
  { key: "trailing_stop_pct", percent: true },
  { key: "atr_stop_mult" },
  { key: "max_holding_bars", integer: true },
  { key: "stop_cooldown_bars", integer: true },
  { key: "stop_execution", options: ["", "INTRABAR", "NEXT_BAR"] },
  { key: "max_portfolio_dd_pct", percent: true },
  { key: "daily_loss_limit_pct", percent: true },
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
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const active = Object.keys(riskBody(value)).length;
  return (
    <div>
      <button className="mb-1 flex w-full items-center justify-between text-xs font-medium uppercase text-muted" onClick={() => setOpen(!open)}>
        <span>{t("risk.title")}{active ? ` (${active})` : ""}</span>
        <span>{open ? "−" : "+"}</span>
      </button>
      {open && (
        <div className="space-y-2">
          {FIELDS.map((f) => {
            const label = t(`risk.${f.key}.label` as MessageKey);
            return (
              <label key={f.key} className="block text-xs text-muted" title={t(`risk.${f.key}.hint` as MessageKey)}>
                {label}
                {f.options ? (
                  <select className="input mt-1" value={value[f.key] ?? ""} onChange={(e) => onChange({ ...value, [f.key]: e.target.value })}>
                    {f.options.map((o) => <option key={o} value={o}>{o || t("risk.default")}</option>)}
                  </select>
                ) : (
                  <input
                    className="input mt-1"
                    inputMode="decimal"
                    aria-label={label}
                    placeholder={t("risk.off")}
                    value={value[f.key] ?? ""}
                    onChange={(e) => onChange({ ...value, [f.key]: e.target.value.replace(/[^0-9.]/g, "") })}
                  />
                )}
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}
