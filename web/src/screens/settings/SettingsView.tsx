import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { SettingsView as SettingsData, ThemePref } from "../../design/contract/settings";
import { Button, Dialog, Screen, Skeleton, Stack, Tabs, Text } from "../../design/primitives";
import { LanguageCard, ThemeCard } from "./AppearanceCard";
import { ErrorNotice } from "./ErrorNotice";
import { HarnessTable } from "./HarnessTable";
import type { SettingsActions } from "./SettingsActions";
import { UpdateCard, type UpdateActions } from "./UpdateCard";
import { RESTART_APP_TEXT, RESTART_TEXT, TABS, isTab, newerOf, type SettingsAddress, type SettingsUi } from "./settings";

// S-31: Settings and update (Spec 16 section 18.28), as tight rows in tabs: General (the version and the update), Theme,
// Language, Harnesses (Spec 16 row 27) and Examples, which reads and runs on its own (ExamplesTab.tsx). The data cache settings are the Storage panel of the
// datasets page.

export interface SettingsViewProps {
  state: ScreenState<SettingsData>;
  ui: SettingsUi;
  /** The theme of this device: the app keeps it, the view only shows it. */
  theme: ThemePref;
  /** The tab the address names and the harness that is open. */
  address: SettingsAddress;
  actions: SettingsActions;
  /** The Examples tab, drawn only while it is open; without it there is no such tab. */
  examples?: ReactNode | undefined;
}

export function SettingsView(props: SettingsViewProps) {
  const { state, ui, actions } = props;
  const data = state.data;
  return (
    <Screen title="Settings" large subtitle={data ? `vth ${data.version.version}` : undefined}>
      <Stack gap={3}>
        {state.stale && state.error && data ? (
          <ErrorNotice tone="warning" title="Settings could not be read again" error={state.error} onRetry={actions.onRetry} />
        ) : null}
        <Body {...props} />
      </Stack>
      {ui.dialog === "install" ? <InstallDialog data={data} ui={ui} actions={actions} /> : null}
    </Screen>
  );
}

function Body(props: SettingsViewProps) {
  const { state } = props;
  if (state.status === "loading") {
    return (
      <Stack gap={4}>
        <Skeleton label="Loading settings" slow={state.slow} shape="detail" rows={4} />
        <Skeleton label="Loading the update" shape="rows" rows={3} />
      </Stack>
    );
  }
  if (!state.data) {
    return (
      <ErrorNotice
        title="Settings did not load"
        error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
        onRetry={props.actions.onRetry}
      />
    );
  }
  return <Loaded {...props} view={state.data} />;
}

function Loaded({ view: data, ui, theme, actions, address, examples }: SettingsViewProps & { view: SettingsData }) {
  const tabs = TABS.filter((tab) => (tab.id === "harnesses" ? data.harnesses : tab.id === "examples" ? examples : true));
  const active = tabs.some((tab) => tab.id === address.tab) ? address.tab : "general";
  return (
    <Tabs
      label="Settings"
      tabs={tabs}
      active={active}
      onSelect={(id) => {
        if (isTab(id)) {
          actions.onTab(id);
        }
      }}
    >
      {active === "general" ? <UpdateCard data={data} ui={ui} actions={actions} headingLevel={3} /> : null}
      {active === "theme" ? <ThemeCard theme={theme} actions={actions} /> : null}
      {active === "language" ? <LanguageCard locale={data.locale} actions={actions} /> : null}
      {active === "harnesses" && data.harnesses ? <HarnessTable rows={data.harnesses} ui={ui} actions={actions} open={address.harness} /> : null}
      {active === "examples" ? examples : null}
    </Tabs>
  );
}

/** The question before an install: the PC's Settings and the About page of the app below 1 024 px ask the same. */
export function InstallDialog({ data, ui, actions }: { data: SettingsData | null; ui: SettingsUi; actions: UpdateActions }) {
  const info = ui.update.step === "checked" ? ui.update.info : data?.update ?? null;
  const version = newerOf(info) ?? "the release";
  const app = info?.install_mode === "desktop_app";
  return (
    <Dialog
      title={`Install ${version}?`}
      icon="download"
      onClose={actions.onCloseDialog}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={actions.onCloseDialog} />
          <Button variant="primary" label={`Install ${version}`} onPress={actions.onInstall} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>
          {app
            ? `The app downloads ${version}, checks its signature and installs it over ${info?.current_version ?? "this version"}.`
            : `The PC downloads ${version}, checks its signature and its checksum, and installs it over ${data?.version.version ?? "this version"}.`}
        </Text>
        <Text tone="muted">{`Nothing is installed unless the checks pass. ${app ? RESTART_APP_TEXT : RESTART_TEXT}`}</Text>
      </Stack>
    </Dialog>
  );
}
