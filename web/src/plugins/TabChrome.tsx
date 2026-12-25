import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { installedTier, type JsPluginItem } from "../api/plugins";
import { shownName, shownParts } from "../design/contract/pluginIds";
import { Badge, Button, CopyCode, EmptyState, Notice, OwnerBadge, PluginBar, PluginFrame, PluginId, Screen, Skeleton, Stack, Text } from "../design/primitives";
import { copyText } from "../design/primitives/clipboard";
import type { RunState } from "./host";

// The chrome every JS plugin's tab shares (UX-08m, the design's plugin tab): the back link to Plugins, the title bar with
// the plugin's name, owner's mark, version, state, the origins it may reach and Reload, the quiet sandbox frame with its caption,
// and the states that are not the plugin's own (starting, did not open, not installed, broken). The host never installs
// or removes anything here: a command to copy says how, in a terminal.

const CLI = "vth";

/** An id a JS plugin can have: `<owner>/<name>`, lower-case letters, digits and dashes. The address is typed or followed
 * from a link, so a command is shown only for an id of this shape: never one with a space, `;` or `$(` in it. */
const JS_ID = /^[a-z0-9][a-z0-9-]{0,38}\/[a-z0-9][a-z0-9-]{0,47}$/;
export const isJsId = (id: string): boolean => JS_ID.test(id);

/** What `vth plugins js-install` checks for a plugin by its id from the catalog: it installs nothing. */
export const installCheckCommand = (id: string): string => `${CLI} plugins js-install ${id} --dry-run`;
export const removeCommand = (id: string): string => `${CLI} plugins js-remove ${id}`;

/** The caption of the frame: what the sandbox lets the plugin reach. */
export function captionOf(item: Pick<JsPluginItem, "connect">, worker: boolean): string {
  if (worker) {
    return "Sandboxed worker: it has no page, the host draws what it sends";
  }
  return item.connect.length === 0 ? "Sandboxed plugin frame: it connects nowhere, nothing leaves this computer" : "Sandboxed plugin frame: connects to the origins above only";
}

const STATUS: Record<RunState, ReactNode> = {
  loading: <Badge label="Loading" tone="info" icon="refresh" announce />,
  running: <Badge label="Running" tone="success" dot announce />,
  disconnected: <Badge label="Disconnected" tone="warning" icon="wifiOff" announce />,
  blocked: <Badge label="Blocked host" tone="danger" icon="shield" announce />,
  crashed: <Badge label="Crashed" tone="danger" icon="alert" announce />,
};

export function Status({ state }: { state: RunState }) {
  return <>{STATUS[state]}</>;
}

/** Back to the Plugins page. */
function useBack(): { label: string; onPress: () => void } {
  const navigate = useNavigate();
  return { label: "Plugins", onPress: () => void navigate("/plugins") };
}

/** A command to copy, with Copy marked once pressed. */
function Command({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  return <CopyCode label={label} value={value} copied={copied} onCopy={() => void copyText(value).then(setCopied)} />;
}

/** Its shown name and its mark, by one tier: a plugin installed by hand is not Official by its name. */
function Identity({ item }: { item: JsPluginItem }) {
  const tier = installedTier(item);
  return (
    <>
      <Text variant="mono" size="sm">
        <PluginId {...shownParts(item.id, tier)} />
      </Text>
      <OwnerBadge tier={tier} />
    </>
  );
}

export interface TabBarProps {
  item: JsPluginItem;
  status: ReactNode;
  /** Reload is the way out: it is the main button. */
  urgent?: boolean;
  busy?: boolean;
  onReload: () => void;
}

/** The line under the title: who the plugin is, its version and state, where it may connect, what it sends, Reload. */
export function TabBar({ item, status, urgent = false, busy = false, onReload }: TabBarProps) {
  return (
    <PluginBar
      icon="puzzle"
      identity={<Identity item={item} />}
      version={item.version}
      status={status}
      originsLabel="May connect to"
      origins={item.connect}
      noOrigins="No network"
      sends={item.sends || undefined}
      actions={<Button variant={urgent ? "primary" : "secondary"} icon="refresh" label="Reload" context={shownName(item.id, installedTier(item))} busy={busy} onPress={onReload} />}
    />
  );
}

/** The page of a plugin tab: its title, the back link to Plugins and the chrome under it. */
export function TabScreen({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Screen title={title} large back={useBack()}>
      <Stack gap={3}>{children}</Stack>
    </Screen>
  );
}

/** The host is reading the installed plugins: the id as the title, Loading in the bar and a skeleton in the frame. */
export function ChromeLoading({ id }: { id: string }) {
  return (
    <TabScreen title={id}>
      <PluginBar icon="puzzle" version={null} status={STATUS.loading} originsLabel="May connect to" origins={[]} noOrigins="Reading the manifest" />
      <PluginFrame label="Plugin frame" caption="Sandboxed plugin frame" busy>
        <Skeleton label="Starting the plugin" shape="chart" />
      </PluginFrame>
    </TabScreen>
  );
}

/** The host could not read the installed plugins. */
export function ChromeFailed({ id, error, onRetry }: { id: string; error: string; onRetry: () => void }) {
  return (
    <TabScreen title={id}>
      <Notice tone="danger" title="The plugin did not open" action={{ label: "Try again", onPress: onRetry }}>
        {error}
      </Notice>
    </TabScreen>
  );
}

/** No plugin of that id is installed: how to check one from a terminal, and the way back. */
export function ChromeNotInstalled({ id }: { id: string }) {
  const navigate = useNavigate();
  return (
    <TabScreen title={id}>
      <EmptyState icon="puzzle" title={`${id} is not installed`} headingLevel={2}>
        <Stack gap={3}>
          {isJsId(id) ? (
            <>
              <Text tone="muted">
                No plugin of that id is installed on this PC. A plugin is installed from a terminal or the marketplace, never from its tab. This command
                checks it first and installs nothing.
              </Text>
              <Command label="Install check command" value={installCheckCommand(id)} />
            </>
          ) : (
            <Text tone="muted">This address names no plugin: an id is an owner and a name, in lower-case letters, digits and dashes.</Text>
          )}
          <Stack direction="row" gap={2}>
            <Button variant="secondary" icon="puzzle" label="Open Plugins" onPress={() => void navigate("/plugins")} />
            <Button variant="secondary" label="Open the marketplace" onPress={() => void navigate("/plugins/marketplace")} />
          </Stack>
        </Stack>
      </EmptyState>
    </TabScreen>
  );
}

/** Installed, and its files cannot be read or its entry cannot run: the frame is not started. */
export function ChromeBroken({ item, error, onReload }: { item: JsPluginItem; error: string; onReload: () => void }) {
  return (
    <TabScreen title={item.title}>
      <TabBar item={item} status={<Badge label="Broken" tone="danger" icon="alert" announce />} onReload={onReload} />
      <Notice tone="danger" title="This plugin does not load">
        {error}
      </Notice>
      <Text tone="muted">The frame was not started.</Text>
      <RemoveCommand id={item.id} />
    </TabScreen>
  );
}

export function RemoveCommand({ id }: { id: string }) {
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">
        To remove it, copy this command and run it in a terminal. This page never removes a plugin.
      </Text>
      <Command label="Remove command" value={removeCommand(id)} />
    </Stack>
  );
}
