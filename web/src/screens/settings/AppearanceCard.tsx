import type { Locale, ThemePref } from "../../design/contract/settings";
import { BareField, Segmented, Select, SettingList, SettingRow } from "../../design/primitives";
import type { SettingsActions } from "./SettingsActions";
import { LOCALE_OPTIONS, THEME_OPTIONS, isLocale, isThemePref } from "./settings";

// Theme and language (Spec 16 row 34): display choices that belong to each device, so they are kept on this
// device and never sent to the PC.

export function AppearanceCard({ theme, locale, actions }: { theme: ThemePref; locale: Locale; actions: SettingsActions }) {
  return (
    <SettingList>
      <SettingRow label="Theme" hint="Auto follows this device.">
        <Segmented
          label="Theme"
          value={theme}
          options={THEME_OPTIONS}
          onChange={(value) => {
            if (isThemePref(value)) {
              actions.onTheme(value);
            }
          }}
        />
      </SettingRow>
      <SettingRow label="Language" hint="Saved on this device only.">
        <BareField fixed>
          <Select
            label="Language"
            value={locale}
            options={LOCALE_OPTIONS}
            onChange={(value) => {
              if (isLocale(value)) {
                actions.onLocale(value);
              }
            }}
          />
        </BareField>
      </SettingRow>
    </SettingList>
  );
}
