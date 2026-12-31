import { useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { SettingsView } from "../../design/contract/settings";
import type { AppLink } from "../app-shell/AppShellView";
import { useSettings, type UpdateOptions } from "../settings/Settings";
import { AboutPage } from "./AboutPage";
import { AppearancePage } from "./AppearancePage";
import { SettingsList } from "./SettingsList";
import { TabsPage } from "./TabsPage";
import { TroubleshootingPage, diagnosticsOf } from "./TroubleshootingPage";
import type { SettingsPageId } from "./pages";

// Settings below 1 024 px: the list or one of its pages, whichever the address names. The version is read once for all of
// them, and an install goes on while a person looks at another page. The clock is the shell's.

export interface AppSettingsProps extends UpdateOptions {
  link: AppLink;
  /** The open page; null: the list. */
  page: SettingsPageId | null;
  /** Put text on the clipboard. */
  copy: (text: string) => void;
  /** Ask the server again; settles when it has answered, or has not. */
  onTry: () => Promise<unknown>;
  onOpen: (page: SettingsPageId) => void;
  onBack: () => void;
}

export function AppSettings({ link, page, copy, onTry, onOpen, onBack, ...options }: AppSettingsProps) {
  const { state, ui, actions } = useSettings(options);
  switch (page) {
    case null:
      return <SettingsList link={link} onOpen={onOpen} />;
    case "appearance":
      return <AppearancePage onBack={onBack} />;
    case "tabs":
      return <TabsPage onBack={onBack} />;
    case "troubleshooting":
      return <Troubleshooting state={state} link={link} copy={copy} onTry={onTry} onRetry={actions.onRetry} onBack={onBack} />;
    case "about":
      return <AboutPage state={state} ui={ui} actions={actions} onBack={onBack} />;
  }
}

/** The page with what a person did on it since it opened. */
function Troubleshooting({ state, link, copy, onTry, onRetry, onBack }: Pick<AppSettingsProps, "link" | "copy" | "onTry" | "onBack"> & { state: ScreenState<SettingsView>; onRetry: () => void }) {
  const [trying, setTrying] = useState(false);
  const [copied, setCopied] = useState(false);
  const version = state.data?.version;
  return (
    <TroubleshootingPage
      state={state}
      link={link}
      trying={trying}
      copied={copied}
      onTry={() => {
        setTrying(true);
        void onTry().finally(() => setTrying(false));
        if (state.error) {
          onRetry();
        }
      }}
      onCopy={() => {
        if (version) {
          copy(diagnosticsOf(version, link));
          setCopied(true);
        }
      }}
      onRetry={onRetry}
      onBack={onBack}
    />
  );
}
