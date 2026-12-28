import { useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../api/cli";
import { installedTier, type JsPluginItem } from "../api/plugins";
import type { ErrorView } from "../design/contract/common";
import { shownName, shownParts } from "../design/contract/pluginIds";
import { Badge, Button, CopyCode, EmptyState, Notice, OwnerBadge, PluginBar, PluginFrame, PluginId, Screen, Skeleton, Stack, Text, type IconName } from "../design/primitives";
import { copyText } from "../design/primitives/clipboard";
import { ErrorNotice } from "../screens/overview/ErrorNotice";
import { SLOW_AFTER_MS } from "../screens/shared/state";
import type { RunState } from "./host";
import type { FrameState } from "./view/types";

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

/** The icons a manifest may name; any other name is a puzzle piece. */
const ICONS: readonly IconName[] = ["chart", "layers", "globe", "database", "zap", "bell", "clock", "grid", "server", "optimize", "puzzle", "monitor", "wallet"];
export const iconOf = (item: Pick<JsPluginItem, "icon"> | null): IconName => ICONS.find((name) => name === item?.icon) ?? "puzzle";

/** What a sandboxed page that connects nowhere reads through vth, by the permissions of its manifest. */
const READS: Readonly<Record<string, string>> = {
  "": "it connects nowhere, nothing leaves this computer",
  "market.read": "reads market data through vth, nothing leaves this computer",
  "broker.read": "reads the account through vth, read only, nothing leaves this computer",
  "broker.read market.read": "reads market data and the account through vth, read only, nothing leaves this computer",
  "system.read": "reads the numbers of this server, nothing leaves this computer",
  "usage.read": "reads token and cost totals only, nothing leaves this computer",
};

/** The caption of a page's frame: what the sandbox lets the plugin read and reach. A worker's frame has its own
 *  (`CAPTION` of the view). */
export function captionOf(item: Pick<JsPluginItem, "connect" | "permissions">): string {
  if (item.connect.length > 0) {
    const reads = item.permissions.includes("market.read") ? "reads market data only, connects to the origins above" : "connects to the origins above only";
    return `Sandboxed plugin frame: ${reads}`;
  }
  return `Sandboxed plugin frame: ${READS[[...item.permissions].sort().join(" ")] ?? READS[""]}`;
}

const BROKEN = <Badge label="Broken" tone="danger" icon="alert" announce />;

const STATUS: Record<RunState, ReactNode> = {
  loading: <Badge label="Loading" tone="info" icon="refresh" announce />,
  running: <Badge label="Running" tone="success" dot announce />,
  disconnected: <Badge label="Disconnected" tone="warning" icon="wifiOff" announce />,
  blocked: <Badge label="Blocked host" tone="danger" icon="shield" announce />,
  crashed: <Badge label="Crashed" tone="danger" icon="alert" announce />,
};

/** What a worker's own tab knows and the run does not say. */
const WORKER_STATUS: Partial<Record<FrameState, ReactNode>> = {
  waiting: <Badge label="Waiting" tone="info" icon="clock" announce />,
  unresponsive: <Badge label="Not answering" tone="danger" icon="alert" announce />,
  rejected: <Badge label="View refused" tone="warning" icon="alert" announce />,
  stale: <Badge label="No new view" tone="warning" icon="clock" announce />,
};

/** What a worker plugin's frame is at: its state and whether the browser tab is hidden. */
export interface WorkerFrame {
  state: FrameState;
  hidden: boolean;
}

/** The state of the plugin: the run, or, for a worker that runs, what its view is at. */
export function Status({ state, worker = null, failed = false }: { state: RunState; worker?: WorkerFrame | null; failed?: boolean }) {
  if (failed) return BROKEN;
  if (worker?.state === "unresponsive") return <>{WORKER_STATUS.unresponsive}</>;
  if (worker && state === "running") {
    return <>{WORKER_STATUS[worker.state] ?? (worker.hidden ? <Badge label="Paused" tone="info" icon="pause" announce /> : STATUS.running)}</>;
  }
  return <>{STATUS[state]}</>;
}

/** True once `active` has lasted ten seconds: a skeleton then says that it still works. */
export function useSlow(active: boolean): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!active) {
      setSlow(false);
      return undefined;
    }
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [active]);
  return slow;
}

/** The skeleton of a frame that is starting, "Still working..." after ten seconds. */
export function Starting() {
  return <Skeleton label="Starting the plugin" shape="chart" slow={useSlow(true)} />;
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
      icon={iconOf(item)}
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
        <Starting />
      </PluginFrame>
    </TabScreen>
  );
}

/** A failed read of the installed plugins, in the server's own words with its problems. */
function readErrorOf(error: unknown): ErrorView {
  const problems = error instanceof ApiError ? error.problems.map((message) => ({ field: "", message })) : [];
  return { code: "ERROR", message: error instanceof Error ? error.message : String(error), problems, retryable: true, command: null };
}

/** The host could not read the installed plugins. */
export function ChromeFailed({ id, error, onRetry }: { id: string; error: unknown; onRetry: () => void }) {
  return (
    <TabScreen title={id}>
      <ErrorNotice title="The plugin did not open" error={readErrorOf(error)} onRetry={onRetry} />
    </TabScreen>
  );
}

/** No plugin of that id is installed: how to check one from a terminal, and the way back. `id` is a bare name at an
 *  address from before the owner (`old`): no command can name such a plugin. */
export function ChromeNotInstalled({ id, old = false }: { id: string; old?: boolean }) {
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
          ) : old ? (
            <Text tone="muted">No plugin of that name is installed on this PC. The marketplace lists the ones you can install.</Text>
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

/** Installed, and its files cannot be read, or its entry is of no kind that runs (`title`): the frame is not started. */
export function ChromeBroken({ item, error, title = "Installed, and its files cannot be read", onReload }: { item: JsPluginItem; error: string; title?: string; onReload: () => void }) {
  return (
    <TabScreen title={item.title}>
      <TabBar item={item} status={BROKEN} onReload={onReload} />
      <Notice tone="danger" title={title}>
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
