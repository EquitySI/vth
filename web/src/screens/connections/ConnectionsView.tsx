import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { ConnectionsView as ConnectionsData } from "../../design/contract/connections";
import { Button, Notice, Screen, Skeleton, Stack, Tabs } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { formatCount, plural } from "../shared/format";
import { ActingTab } from "./ActingTab";
import { ActivityTab } from "./ActivityTab";
import type { ConnectionsActions } from "./ConnectionsActions";
import { Dialogs } from "./Dialogs";
import { KeysTab } from "./KeysTab";
import { activeGrants, keyCounts, pending, type ConnectionsUi, type Tab } from "./connections";

// S-28: Connections (Spec 16 section 18.27, Spec 38, PC only): the export keys, acting over MCP, and the acting
// log. Making a key shows the key once; every revoke asks first and says what it does not stop.

export interface ConnectionsViewProps {
  state: ScreenState<ConnectionsData>;
  ui: ConnectionsUi;
  actions: ConnectionsActions;
  /** The switch to the other part of /live/connectors, drawn first in the page's actions. */
  switcher?: ReactNode;
}

export function ConnectionsView(props: ConnectionsViewProps) {
  const { state, ui, actions, switcher } = props;
  const data = state.data;
  const counts = data ? keyCounts(data.keys) : null;
  const subtitle = data
    ? `${plural(counts?.active ?? 0, "active key")}, ${plural(activeGrants(data.grants).length, "acting grant")}`
    : undefined;
  return (
    <Screen
      title="Connections"
      subtitle={subtitle}
      aside={
        data || switcher ? (
          <Stack direction="row" gap={2} align="center" wrap>
            {switcher}
            {data ? (
              <>
                <Button variant="secondary" icon="refresh" label="Refresh" busy={state.stale && !state.error} onPress={actions.onRefresh} />
                <Button variant="primary" icon="plus" label="Create export key" popup="dialog" onPress={actions.onOpenCreate} />
              </>
            ) : null}
          </Stack>
        ) : null
      }
    >
      <Stack gap={4}>
        {state.stale && state.error && data ? (
          <ErrorNotice tone="warning" title="Connections could not be read again" error={state.error} onRetry={actions.onRefresh} retryLabel="Try again" />
        ) : null}
        {ui.problem ? (
          <Notice
            tone="danger"
            title="The change was not made"
            action={{ label: "Dismiss", onPress: actions.onDismissProblem, variant: "secondary" }}
          >
            {ui.problem}
          </Notice>
        ) : null}
        <Body {...props} />
      </Stack>
      {data ? <Dialogs data={data} ui={ui} actions={actions} /> : null}
    </Screen>
  );
}

function Body(props: ConnectionsViewProps) {
  const { state, ui, actions } = props;
  if (state.status === "loading") {
    return (
      <Stack gap={4}>
        <Skeleton label="Loading the export keys" slow={state.slow} shape="detail" rows={3} />
        <Skeleton label="Loading the key list" shape="rows" rows={4} />
      </Stack>
    );
  }
  if (!state.data) {
    return (
      <ErrorNotice
        title="Connections did not load"
        error={
          state.error ?? {
            code: "NETWORK",
            message: "The server did not answer.",
            problems: [],
            retryable: true,
            command: null,
          }
        }
        onRetry={actions.onRetry}
      />
    );
  }
  return <Loaded data={state.data} ui={ui} actions={actions} />;
}

function Loaded({ data, ui, actions }: { data: ConnectionsData; ui: ConnectionsUi; actions: ConnectionsViewProps["actions"] }) {
  const waiting = pending(data.proposals).length;
  return (
    <Stack gap={4}>
      {waiting > 0 && ui.tab !== "acting" ? (
        <Notice
          tone="info"
          icon="bot"
          title={waiting === 1 ? "1 proposal is waiting for you" : `${formatCount(waiting)} proposals are waiting for you`}
          action={{ label: "Open Acting", onPress: () => actions.onTab("acting"), variant: "secondary" }}
        >
          A client proposed an order. It is sent only if you confirm it in a terminal, and it expires after 5 minutes.
        </Notice>
      ) : null}
      <Tabs
        label="Connections"
        tabs={[
          { id: "keys", label: "Export keys", count: data.keys.length },
          { id: "acting", label: "Acting", count: data.grants.length },
          { id: "activity", label: "Activity", count: data.log.length },
        ]}
        active={ui.tab}
        onSelect={(id) => actions.onTab(id as Tab)}
      >
        {ui.tab === "keys" ? <KeysTab data={data} ui={ui} actions={actions} /> : null}
        {ui.tab === "acting" ? <ActingTab data={data} ui={ui} actions={actions} /> : null}
        {ui.tab === "activity" ? <ActivityTab data={data} ui={ui} actions={actions} /> : null}
      </Tabs>
    </Stack>
  );
}
