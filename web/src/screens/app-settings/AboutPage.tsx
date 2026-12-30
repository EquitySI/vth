import type { ScreenState } from "../../design/contract/common";
import type { SettingsView } from "../../design/contract/settings";
import { Skeleton } from "../../design/primitives";
import { ErrorNotice } from "../settings/ErrorNotice";
import { InstallDialog } from "../settings/SettingsView";
import { UpdateCard, type UpdateActions } from "../settings/UpdateCard";
import type { SettingsUi } from "../settings/settings";
import { SettingsPage } from "./SettingsPage";

// The vth of the server and its update (Spec 16 row 33): the same card, commands and question as on the PC.

export interface AboutPageProps {
  state: ScreenState<SettingsView>;
  ui: SettingsUi;
  actions: UpdateActions & { onRetry: () => void };
  onBack: () => void;
}

export function AboutPage({ state, ui, actions, onBack }: AboutPageProps) {
  const data = state.data;
  return (
    <SettingsPage title="About" onBack={onBack}>
      {state.status === "loading" ? (
        <Skeleton label="Loading the versions" shape="grouped" rows={2} slow={state.slow} />
      ) : !data ? (
        state.error ? <ErrorNotice title="The versions did not load" error={state.error} onRetry={actions.onRetry} /> : null
      ) : (
        <>
          {state.stale && state.error ? <ErrorNotice tone="warning" title="The versions could not be read again" error={state.error} onRetry={actions.onRetry} /> : null}
          <UpdateCard data={data} ui={ui} actions={actions} />
        </>
      )}
      {ui.dialog === "install" ? <InstallDialog data={data} ui={ui} actions={actions} /> : null}
    </SettingsPage>
  );
}
