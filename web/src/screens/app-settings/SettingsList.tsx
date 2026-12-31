import { GroupList, Parts, RowIcon, Screen, Section, Stack, useLang, type GroupRow } from "../../design/primitives";
import { CONNECTION_STATE, type AppLink } from "../app-shell/AppShellView";
import { APP_PLACES } from "../app-shell/places";
import { LOCALE_OPTIONS, THEME_OPTIONS } from "../settings/settings";
import { useAppPrefs } from "../shared/appPrefs";
import { SETTINGS_PAGES, type SettingsPageId } from "./pages";

// Settings of the phone and the tablet: one list in groups, each row with what is chosen now under its name. The list waits
// for nothing: what the server has to say is on the page of its row.

export function SettingsList({ link, onOpen }: { link: AppLink; onOpen: (page: SettingsPageId) => void }) {
  const { prefs } = useAppPrefs();
  const { lang } = useLang();
  const row = (id: SettingsPageId, second: GroupRow["second"]): GroupRow => ({
    id,
    lead: <RowIcon name={SETTINGS_PAGES[id].icon} />,
    title: SETTINGS_PAGES[id].title,
    second,
    wrap: true,
    onPress: () => onOpen(id),
  });
  return (
    <Screen title="Settings" large host>
      <Stack gap={4}>
        <Section label="Look and order">
          <GroupList
            label="Look and order"
            rows={[
              row("appearance", <Parts items={[THEME_OPTIONS.find((item) => item.value === prefs.theme)?.label, LOCALE_OPTIONS.find((item) => item.value === lang)?.label]} />),
              row("tabs", <Parts separator=", " items={prefs.tabs.map((id) => APP_PLACES[id].label)} />),
            ]}
          />
        </Section>
        <Section label="Help">
          <GroupList label="Help" rows={[row("troubleshooting", CONNECTION_STATE[link.connection].word), row("about", link.version ? `vth ${link.version}` : "Versions and the update")]} />
        </Section>
      </Stack>
    </Screen>
  );
}
