import { DEFAULT_PREFS } from "../../design/contract/appPrefs";
import { AgentViewArt, Text, TileChoice } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { SettingsPage } from "./SettingsPage";

// What a tap on an agent opens first.

export function AgentViewPage({ onBack }: { onBack: () => void }) {
  const { prefs, change, reset } = useAppPrefs();
  return (
    <SettingsPage title="Agent view" onBack={onBack} reset={{ label: "Reset the agent view", off: prefs.agentView === DEFAULT_PREFS.agentView, onPress: () => reset("agentView") }}>
      <Text tone="muted">What a tap on an agent opens first. The other one is always one tap away.</Text>
      <TileChoice
        label="Agent view"
        size="lg"
        value={prefs.agentView}
        options={[
          { value: "chats", label: "Its chats", note: "The newest first", art: <AgentViewArt view="chats" /> },
          { value: "settings", label: "Its settings", note: "Model, skills and reach", art: <AgentViewArt view="settings" /> },
        ]}
        onChange={(agentView) => change({ agentView })}
      />
    </SettingsPage>
  );
}
