import { GroupList, RowIcon, Section, Text } from "../../design/primitives";
import { SettingsPage, soonRow } from "./SettingsPage";

// Voice, Notifications and the Example fund: what works today, and what no computer serves to a phone yet, named and said so.

export function VoicePage({ onBack }: { onBack: () => void }) {
  return (
    <SettingsPage title="Voice" onBack={onBack}>
      <GroupList
        label="Voice"
        rows={[
          soonRow("dictate", "mic", "Dictate a message", "The keyboard of this device can dictate in any message."),
          soonRow("language", "globe", "Spoken language", "It will follow the language of the app until you change it."),
          soonRow("read", "play", "Read answers aloud", "The screen reader of this device reads every answer."),
        ]}
      />
      <Text tone="muted" size="sm">
        No sound is recorded or sent by this app.
      </Text>
    </SettingsPage>
  );
}

export function NotificationsPage({ onBack, onActivity }: { onBack: () => void; onActivity: () => void }) {
  return (
    <SettingsPage title="Notifications" onBack={onBack}>
      <Section label="In the app">
        <GroupList
          label="In the app"
          rows={[
            {
              id: "activity",
              lead: <RowIcon name="bell" />,
              title: "Activity",
              second: "Alerts, questions and finished work",
              wrap: true,
              onPress: onActivity,
            },
          ]}
        />
      </Section>
      <Section label="On this device">
        <GroupList
          label="On this device"
          rows={[
            soonRow("push", "phone", "With the app closed", "Today the app tells you only while it is open."),
            soonRow("routing", "laptop", "Which computers notify", "Today only the computer the app is on is heard."),
            soonRow("quiet", "moon", "Quiet hours", "Use the quiet mode of this device until then."),
          ]}
        />
      </Section>
    </SettingsPage>
  );
}

export function ExampleFundPage({ onBack }: { onBack: () => void }) {
  return (
    <SettingsPage title="Example fund" onBack={onBack}>
      <Text>A full team to look around in: agents in departments, paused schedules and demo accounts. Nothing in it trades.</Text>
      <GroupList label="Example fund" rows={[soonRow("examples", "sparkles", "Set it up from this device", "Make it or remove it on the computer, in Settings there.")]} />
    </SettingsPage>
  );
}
