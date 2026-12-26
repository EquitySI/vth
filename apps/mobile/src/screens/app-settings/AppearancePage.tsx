import { ACCENTS, DEFAULT_PREFS, type AccentId, type DensityId, type TextSizeId, type ThemePref } from "../../design/contract/appPrefs";
import { AccentArt, DensityArt, Dot, GroupList, Monogram, PreviewBox, Section, Text, TextSizeArt, ThemeArt, TileChoice, useLang, type Lang } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { SettingsPage } from "./SettingsPage";

// How the app looks on this device: the theme, the accent, the text size, how close the rows of a list are, and the language.
// Every choice is at work at once, in the preview and in the whole app; none of it leaves the device.

export const THEMES: readonly { value: ThemePref; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

/** A language is named in itself. */
const LANGUAGES: readonly { value: Lang; label: string }[] = [
  { value: "en", label: "English" },
  { value: "vi", label: "Tiếng Việt" },
];

export const ACCENT_NAME: Readonly<Record<AccentId, string>> = { blue: "Blue", violet: "Violet", teal: "Teal", pink: "Pink", graphite: "Graphite" };

/** Three steps are offered. `small` stays valid in what a device kept. */
const SIZES: readonly { value: TextSizeId; label: string }[] = [
  { value: "standard", label: "Standard" },
  { value: "large", label: "Large" },
  { value: "largest", label: "Largest" },
];

/** Two are offered. `roomy` stays valid in what a device kept. */
const SPACING: readonly { value: DensityId; label: string; note: string; rows: number }[] = [
  { value: "standard", label: "Comfortable", note: "Room around each row", rows: 3 },
  { value: "compact", label: "Compact", note: "More rows on a screen", rows: 5 },
];

const LOOK = ["theme", "accent", "textSize", "density"] as const;

export function AppearancePage({ onBack }: { onBack: () => void }) {
  const { prefs, change, reset } = useAppPrefs();
  const { lang, setLang } = useLang();
  return (
    <SettingsPage
      title="Appearance"
      onBack={onBack}
      reset={{ label: "Reset the look", off: LOOK.every((name) => prefs[name] === DEFAULT_PREFS[name]), onPress: () => reset(...LOOK) }}
    >
      <PreviewBox label="Preview">
        <GroupList
          label="Preview"
          rows={[
            { id: "a", lead: <Monogram name="father" />, title: "Morning brief", second: <Dot tone="info" label="Working" />, time: "2 min ago" },
            { id: "b", lead: <Monogram name="demo-research" />, title: "Weekly review", second: "Three alphas are ready", wrap: true, time: "1 h ago" },
          ]}
        />
      </PreviewBox>
      <Section label="Theme">
        <TileChoice label="Theme" value={prefs.theme} options={THEMES.map((item) => ({ ...item, art: <ThemeArt theme={item.value} /> }))} onChange={(theme) => change({ theme })} />
      </Section>
      <Section label="Accent color">
        <TileChoice
          label="Accent color"
          size="sm"
          value={prefs.accent}
          options={ACCENTS.map((value) => ({ value, label: ACCENT_NAME[value], art: <AccentArt accent={value} /> }))}
          onChange={(accent) => change({ accent })}
        />
      </Section>
      <Section label="Text size">
        <TileChoice label="Text size" value={prefs.textSize} options={SIZES.map((item) => ({ ...item, art: <TextSizeArt size={item.value} /> }))} onChange={(textSize) => change({ textSize })} />
      </Section>
      <Section label="Lists">
        <TileChoice
          label="Lists"
          size="lg"
          value={prefs.density}
          options={SPACING.map(({ rows, ...item }) => ({ ...item, art: <DensityArt rows={rows} /> }))}
          onChange={(density) => change({ density })}
        />
      </Section>
      <Section label="Language">
        <GroupList label="Language" rows={LANGUAGES.map((item) => ({ id: item.value, title: item.label, checked: item.value === lang, onPress: () => setLang(item.value) }))} />
      </Section>
      <Text tone="muted" size="sm">
        Kept on this device only. Reset the look keeps the language.
      </Text>
    </SettingsPage>
  );
}
