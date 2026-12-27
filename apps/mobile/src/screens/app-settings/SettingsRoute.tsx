import { useLocalSearchParams } from "expo-router";
import { useOpenAddress } from "../app-shell/AppShell";
import { AppSettings } from "./AppSettings";
import { pageOfTab, settingsPageOf } from "./pages";

/** `/settings`, `/settings/<page>`, and the tabs of the web's Settings (`/settings?tab=theme`). */
export function SettingsRoute() {
  const { page, tab } = useLocalSearchParams<{ page?: string; tab?: string }>();
  return <AppSettings page={settingsPageOf(page) ?? pageOfTab(tab)} navigate={useOpenAddress()} />;
}
