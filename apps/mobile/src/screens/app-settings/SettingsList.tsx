import type { AppPrefs, TextSizeId } from "../../design/contract/appPrefs";
import { BAR_PLACES } from "../../design/contract/appPrefs";
import type { Computer } from "../../design/contract/computers";
import { own } from "../../design/i18n";
import { GroupList, Parts, RowIcon, Screen, Section, Stack, type GroupRow } from "../../design/primitives";
import { COMPUTER_STATE } from "../app-shell/computers";
import { usePlaceName } from "../app-shell/places";
import { useAppPrefs } from "../shared/appPrefs";
import { ACCENT_NAME, THEMES } from "./AppearancePage";
import { SETTINGS_PAGES, type SettingsPageId } from "./pages";

// Settings of the phone and the tablet: one list in groups, each row with what is chosen now under its name. The list waits
// for nothing: what a computer has to say is on the page of its row.

export interface SettingsListProps {
  /** The page that is open beside the list. */
  open: SettingsPageId | null;
  /** The computer the app is on, and how many are paired; null while the list of them is not known. */
  computer: Computer | null;
  computers: number | null;
  onOpen: (page: SettingsPageId) => void;
  onComputers: () => void;
}

const SIZE_WORD: Readonly<Record<TextSizeId, string>> = { small: "Small text", standard: "Standard text", large: "Large text", largest: "Largest text" };

function chosen(prefs: AppPrefs): { shown: number; newChat: string } {
  const { agent, harness } = prefs.newChat;
  return {
    shown: prefs.feedCards.filter((card) => card.shown).length,
    newChat: agent && harness ? "Your agent and model" : agent ? "Your agent" : harness ? "Your model" : "The computer chooses",
  };
}

export function SettingsList({ open, computer, computers, onOpen, onComputers }: SettingsListProps) {
  const { prefs } = useAppPrefs();
  const placeName = usePlaceName();
  const { shown, newChat } = chosen(prefs);
  const row = (id: SettingsPageId, second: GroupRow["second"]): GroupRow => ({
    id,
    lead: <RowIcon name={SETTINGS_PAGES[id].icon} />,
    title: SETTINGS_PAGES[id].title,
    second,
    wrap: true,
    current: id === open,
    onPress: () => onOpen(id),
  });
  return (
    <Screen title="Settings" large host>
      <Stack gap={4}>
        <GroupList
          label="Computers"
          rows={[
            {
              id: "computers",
              lead: <RowIcon name="laptop" />,
              title: "Computers",
              second: computer ? <Parts items={[own(computer.name), COMPUTER_STATE[computer.state].word]} /> : computers === 0 ? "No computer is paired" : null,
              meta: computers !== null && computers > 1 ? `${computers} paired` : null,
              onPress: onComputers,
            },
          ]}
        />
        <Section label="Look and order">
          <GroupList
            label="Look and order"
            rows={[
              row("appearance", <Parts items={[THEMES.find((item) => item.value === prefs.theme)?.label, ACCENT_NAME[prefs.accent], SIZE_WORD[prefs.textSize]]} />),
              row("tabs", <Parts separator=", " items={prefs.tabs.slice(0, BAR_PLACES).map(placeName)} />),
              row("feed", shown === prefs.feedCards.length ? "All shown" : `${shown} of ${prefs.feedCards.length} shown`),
            ]}
          />
        </Section>
        <Section label="Agents and chats">
          <GroupList
            label="Agents and chats"
            rows={[
              row("agent-view", prefs.agentView === "chats" ? "Its chats first" : "Its settings first"),
              row("new-chat", newChat),
              row("voice", "Not available yet"),
              row("notifications", "While the app is open"),
            ]}
          />
        </Section>
        <Section label="Help">
          <GroupList label="Help" rows={[row("example-fund", "Not available yet"), row("troubleshooting", "Connection, diagnostics, reset"), row("about", computer?.version ? `vth ${computer.version}` : "Versions and the update")]} />
        </Section>
      </Stack>
    </Screen>
  );
}
