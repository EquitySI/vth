import { Badge, Disclosure, SettingList, SettingRow, Stack, Text } from "../../design/primitives";
import { formatCount } from "../shared/format";
import type { BuilderModel } from "./model";

// "Advanced: defaults used": what the fit uses without asking, read only. Opening it changes nothing; the fit sends these.

export function advancedRows(model: BuilderModel): [string, string][] {
  const { settings } = model;
  const cash = Number(settings.initial_cash);
  return [
    ["Initial cash", Number.isFinite(cash) ? formatCount(cash) : settings.initial_cash],
    ["Fill at", settings.fill_at === "NEXT_OPEN" ? "Next open" : "Next close"],
    ["Fees", model.profile ? `From the profile ${model.profile}` : "From the profile you choose"],
    ["Slippage", `${settings.slippage_bps} bps`],
    ["Max gross leverage", `${settings.max_gross_leverage}x`],
    ["Walk-forward window", `${settings.window_days} days, ${settings.mode}`],
    ["Walk-forward step", `${settings.step_days} days`],
    ["Embargo", `${settings.embargo_days} days`],
    ["Holdout", `${settings.holdout_months} months kept out of every fold`],
  ];
}

export function AdvancedFold({ model }: { model: BuilderModel }) {
  return (
    <Disclosure label="Advanced: defaults used" note="Not editable here">
      <Stack gap={1}>
        <SettingList>
          {advancedRows(model).map(([label, value]) => (
            <SettingRow key={label} label={label}>
              <Text align="end" variant="number">{value}</Text>
            </SettingRow>
          ))}
        </SettingList>
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label="Not editable here" quiet />
          <Text size="sm" tone="muted">The fit uses these defaults; none has been validated on data. The holdout is looked at on purpose, once, after the fit.</Text>
        </Stack>
      </Stack>
    </Disclosure>
  );
}
