import type { ScreenState } from "../../design/contract/common";
import type { DataSettingsView, SettingsView as SettingsData, ThemePref } from "../../design/contract/settings";
import { Button, Columns, Dialog, Screen, SectionLinks, SettingSection, Skeleton, Stack, Text } from "../../design/primitives";
import { AppearanceCard } from "./AppearanceCard";
import { ClearCacheDialog, DataSection } from "./DataSection";
import { ErrorNotice } from "./ErrorNotice";
import type { SettingsActions } from "./SettingsActions";
import { UpdateCard } from "./UpdateCard";
import { RESTART_APP_TEXT, RESTART_TEXT, SECTIONS, isSection, newerOf, type SettingsAddress, type SettingsUi } from "./settings";

// S-31: Settings and update (Spec 16 section 18.28), as tight rows: the update with the version that runs, and the
// display choices, then the Data section (S-38, Spec 16 section 18.35). The design's harness table and the phone's
// pairing data are taken over by the packages that build them (Spec 16 section 13.2 row 27).

export interface SettingsViewProps {
  state: ScreenState<SettingsData>;
  /** The Data section's own loading: it is read apart and again every 10 s. */
  data: ScreenState<DataSettingsView | null>;
  ui: SettingsUi;
  /** The theme of this device: the app keeps it, the view only shows it. */
  theme: ThemePref;
  /** The section the address names. */
  address: SettingsAddress;
  actions: SettingsActions;
}

export function SettingsView(props: SettingsViewProps) {
  const { state, ui, actions } = props;
  const data = state.data;
  return (
    <Screen
      title="Settings"
      large
      subtitle={data ? `vth ${data.version.version}` : undefined}
      aside={
        <SectionLinks
          label="Sections of Settings"
          items={SECTIONS}
          current={props.address.section}
          onPick={(id) => {
            if (isSection(id)) {
              actions.onSection(id);
            }
          }}
        />
      }
    >
      <Stack gap={3}>
        {state.stale && state.error && data ? (
          <ErrorNotice tone="warning" title="Settings could not be read again" error={state.error} onRetry={actions.onRetry} />
        ) : null}
        <Body {...props} />
      </Stack>
      {ui.dialog === "install" ? <InstallDialog data={data} ui={ui} actions={actions} /> : null}
      {ui.dialog === "clear-cache" && props.data.data ? <ClearCacheDialog view={props.data.data} actions={actions} /> : null}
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
        error={
          state.error ?? {
            code: "NETWORK",
            message: "The server did not answer.",
            problems: [],
            retryable: true,
            command: null,
          }
        }
        onRetry={props.actions.onRetry}
      />
    );
  }
  return <Loaded {...props} view={state.data} />;
}

function Loaded({ view: data, data: dataState, ui, theme, actions, address }: SettingsViewProps & { view: SettingsData }) {
  return (
    <Stack gap={4}>
      <SettingSection id="general" title="General" current={address.section === "general"}>
        <Columns
          main={<UpdateCard data={data} ui={ui} actions={actions} headingLevel={3} />}
          side={<AppearanceCard theme={theme} locale={data.locale} actions={actions} />}
          ratio="3:2"
        />
      </SettingSection>
      <DataSection state={dataState} ui={ui.data} actions={actions} current={address.section === "data"} />
    </Stack>
  );
}

function InstallDialog({ data, ui, actions }: { data: SettingsData | null; ui: SettingsUi; actions: SettingsActions }) {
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
