import { GroupList, Section, Text, ThemeArt, TileChoice, useLang } from "../../design/primitives";
import { LOCALE_OPTIONS, THEME_OPTIONS } from "../settings/settings";
import { useAppPrefs } from "../shared/appPrefs";
import { SettingsPage } from "./SettingsPage";

// The theme and the language of this browser. Both are at work at once, on every width: they are the two choices the PC's
// Settings has, kept in the same place.

export function AppearancePage({ onBack }: { onBack: () => void }) {
  const { prefs, change } = useAppPrefs();
  const { lang, setLang } = useLang();
  return (
    <SettingsPage title="Appearance" onBack={onBack}>
      <Section label="Theme">
        <TileChoice label="Theme" value={prefs.theme} options={THEME_OPTIONS.map((item) => ({ ...item, art: <ThemeArt theme={item.value} /> }))} onChange={(theme) => change({ theme })} />
      </Section>
      <Section label="Language">
        <GroupList label="Language" rows={LOCALE_OPTIONS.map((item) => ({ id: item.value, title: item.label, checked: item.value === lang, onPress: () => setLang(item.value) }))} />
      </Section>
      <Text tone="muted" size="sm">
        Kept in this browser only.
      </Text>
    </SettingsPage>
  );
}
