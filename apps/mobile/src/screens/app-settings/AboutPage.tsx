import type { ScreenState } from "../../design/contract/common";
import type { ThisDevice } from "../../design/contract/devices";
import type { VersionInfo } from "../../design/contract/settings";
import { GroupList, Notice, Section, Skeleton } from "../../design/primitives";
import { formatDate } from "../shared/format";
import { NOT_PAIRED } from "../shared/refresh";
import { AppUpdateCard } from "./AppUpdateCard";
import { SettingsPage } from "./SettingsPage";
import { UpdateCard } from "./UpdateCard";
import type { AppUpdate } from "./useAppUpdate";
import type { ComputerUpdate } from "./useComputerUpdate";

// The version of this app with its update, and the vth of the computer with its own (Spec 16 section 18.28). What is about
// this app is there at once, also when the computer does not answer; without a key for it there is nothing more to say here.

export interface AboutPageProps {
  /** The versions of the computer. */
  state: ScreenState<VersionInfo>;
  appVersion: string;
  /** null: this device has no key for the computer. */
  device: ThisDevice | null;
  connected: boolean;
  app: AppUpdate;
  update: ComputerUpdate;
  onRetry: () => void;
  onBack: () => void;
}

export function AboutPage({ state, appVersion, device, connected, app, update, onRetry, onBack }: AboutPageProps) {
  return (
    <SettingsPage title="About" onBack={onBack}>
      <Section label="This app">
        <GroupList
          label="This app"
          rows={[
            { id: "app", title: "Vector Trading", second: `Version ${appVersion}` },
            ...(device ? [{ id: "device", title: "This device", second: device.name, meta: `Paired on ${formatDate(device.paired_at)}`, wrap: true }] : []),
          ]}
        />
      </Section>
      <AppUpdateCard {...app} />
      {state.data ? (
        <UpdateCard version={state.data} connected={connected} {...update} />
      ) : state.status === "loading" ? (
        <Skeleton label="Loading the versions" shape="grouped" rows={2} slow={state.slow} />
      ) : state.error?.code === NOT_PAIRED ? null : (
        <Notice tone="danger" title="The versions did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message}
        </Notice>
      )}
    </SettingsPage>
  );
}
