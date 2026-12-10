import type { ScreenState } from "../../design/contract/common";
import type { PluginItem, PluginsView as PluginsData } from "../../design/contract/plugins";
import {
  Badge,
  Button,
  Card,
  CopyCode,
  Grid,
  Heading,
  KeyValue,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Text,
} from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useNow } from "../shared/clock";
import { EMPTY, formatAgo, plural } from "../shared/format";
import {
  KIND_ADDS,
  KIND_TITLE,
  PROVIDES_LABEL,
  RESTART_TEXT,
  TRUST_TEXT,
  cliFallback,
  cliRefused,
  commandsOf,
  counts,
  providedLabel,
  sourceText,
  type PluginsUi,
} from "./plugins";

// S-27: Plugins (Spec 16 section 18.26, Spec 37, PC only): the two plugin packages, whether each is
// installed and loads, what it adds, and the command to copy into a terminal. A row never has an Install
// button (D-101): a package changes the code that places orders, so it is changed where a person types.

export interface PluginsViewProps {
  state: ScreenState<PluginsData>;
  ui: PluginsUi;
  /** Read the packages again, after a command ran in a terminal. */
  onRefresh: () => void;
  onRetry: () => void;
  /** Copy a command: its id is "<package>:<command id>". */
  onCopy: (id: string, text: string) => void;
  onDismissRestart: () => void;
}

export function PluginsView(props: PluginsViewProps) {
  const { state } = props;
  const data = state.data;
  const total = data ? counts(data) : null;
  const subtitle = !data
    ? undefined
    : `${plural(data.items.length, "package")}, ${total?.installed ?? 0} installed${total?.broken ? `, ${total.broken} not loading` : ""}`;
  return (
    <Screen
      title="Plugins"
      subtitle={subtitle}
      aside={
        data ? (
          <Button
            variant="secondary"
            icon="refresh"
            label="Refresh"
            busy={state.stale && !state.error}
            onPress={props.onRefresh}
          />
        ) : null
      }
    >
      <Stack gap={4}>
        {state.stale && state.error && data ? (
          <ErrorNotice
            tone="warning"
            title="The packages could not be read again"
            error={state.error}
            onRetry={props.onRefresh}
            retryLabel="Try again"
          />
        ) : null}
        <Body {...props} />
      </Stack>
    </Screen>
  );
}

function Body(props: PluginsViewProps) {
  const { state } = props;
  if (state.status === "loading") {
    return (
      <Stack gap={4}>
        <Skeleton label="Loading the plugins" slow={state.slow} shape="cards" />
        <Skeleton label="Loading the plugin commands" shape="rows" rows={3} />
      </Stack>
    );
  }
  if (!state.data) {
    return (
      <ErrorNotice
        title="The plugins did not load"
        error={
          state.error ?? {
            code: "NETWORK",
            message: "The server did not answer.",
            problems: [],
            retryable: true,
            command: null,
          }
        }
        onRetry={props.onRetry}
      />
    );
  }
  return <Loaded {...props} data={state.data} />;
}

function Loaded(props: PluginsViewProps & { data: PluginsData }) {
  const { data, ui, state } = props;
  const now = useNow();
  return (
    <Stack gap={4}>
      <Guidance data={data} />
      {data.changes !== "none" ? <Text tone="muted">{TRUST_TEXT}</Text> : null}
      {cliFallback(data) ? (
        <Notice tone="warning" icon="terminal" title="The vth of your PATH">
          No vth was found next to the Python of this vth, so the commands start with vth from your PATH. Check that it is the same environment.
        </Notice>
      ) : null}
      {cliRefused(data) ? (
        <Notice tone="warning" icon="lock" title="No command can be copied here">
          <Stack gap={2}>
            <Text>The path of vth here cannot go into a command safely. Type the command by hand as docs/cli/14_plugins.md shows.</Text>
            <Text variant="mono">{data.cli}</Text>
          </Stack>
        </Notice>
      ) : null}
      {ui.restart ? (
        <Notice
          tone="warning"
          icon="refresh"
          title="Restart to load the change"
          action={{ label: "Dismiss", onPress: props.onDismissRestart, variant: "secondary" }}
        >
          {RESTART_TEXT}
        </Notice>
      ) : null}
      <Grid min={440} gap={4}>
        {data.items.map((item) => (
          <PackageCard key={item.name} item={item} data={data} ui={ui} onCopy={props.onCopy} />
        ))}
      </Grid>
      <Text size="sm" tone="muted">
        {state.fetched_at
          ? `Read ${formatAgo(state.fetched_at, now)}. This page reads on load and on Refresh, never by itself.`
          : "This page reads on load and on Refresh, never by itself."}
      </Text>
    </Stack>
  );
}

/** How plugins change on this machine: in a terminal, by hand on Windows, or not at all in the bundled build. */
function Guidance({ data }: { data: PluginsData }) {
  if (data.changes === "none") {
    return (
      <Notice tone="warning" icon="lock" title="This build cannot install plugin packages">
        This vth is the desktop app&apos;s bundled build. Install vth with Python on this PC to use plugin packages,
        then open this page again.
      </Notice>
    );
  }
  if (data.changes === "by_hand") {
    return (
      <Notice tone="info" icon="terminal" title="On Windows, change plugins with pip, by hand">
        A plugin package changes the code that places orders, so this page never installs one. Copy the pip command,
        run it in a terminal, then press Refresh to see what loads.
      </Notice>
    );
  }
  return (
    <Notice tone="info" icon="terminal" title="Plugins are changed in a terminal, not here">
      A plugin package changes the code that places orders and chooses child orders, so it is installed, updated and
      removed only by a command you type on this PC. Copy the command below, run it in a terminal, then press Refresh.
    </Notice>
  );
}

function StatusBadge({ item }: { item: PluginItem }) {
  if (item.status === "ok") {
    return <Badge label="Loaded" tone="success" dot />;
  }
  if (item.status === "broken") {
    return <Badge label="Does not load" tone="danger" icon="alert" />;
  }
  return <Badge label="Not installed" tone="muted" />;
}

function PackageCard({
  item,
  data,
  ui,
  onCopy,
}: {
  item: PluginItem;
  data: PluginsData;
  ui: PluginsUi;
  onCopy: (id: string, text: string) => void;
}) {
  const commands = commandsOf(item, data);
  const newer = item.installed && item.latest && item.latest !== item.version ? item.latest : null;
  return (
    <Card
      fill
      title={KIND_TITLE[item.kind]}
      actions={
        <Stack direction="row" gap={2} align="center" wrap>
          {newer ? <Badge label={`Update available: ${newer}`} tone="info" icon="arrowUp" /> : null}
          <StatusBadge item={item} />
        </Stack>
      }
    >
      <Stack gap={4}>
        <Text tone="muted">{KIND_ADDS[item.kind]}</Text>
        <KeyValue
          items={[
            { label: "Package", value: item.name, mono: true },
            { label: "Version", value: item.version ?? EMPTY },
            { label: "Installed from", value: sourceText(item.source, item.installed) },
          ]}
        />
        {item.status === "broken" ? (
          <Notice tone="danger" title="Installed, and it does not load">
            {`${item.error ?? "The check process reported an error."} Remove it, or install it again from a source, then press Refresh.`}
          </Notice>
        ) : null}
        <Provides item={item} />
        {commands.length === 0 ? null : (
          <Stack gap={3}>
            <Heading level={3}>Commands to run in a terminal</Heading>
            {commands.map((command) => {
              const id = `${item.name}:${command.id}`;
              return (
                <Stack key={command.id} gap={1}>
                  <Text weight="medium">{command.label}</Text>
                  <CopyCode
                    label={`${command.label} command for ${KIND_TITLE[item.kind]}`}
                    value={command.command}
                    copied={ui.copied === id}
                    onCopy={() => onCopy(id, command.command)}
                  />
                  {command.note ? (
                    <Text size="sm" tone="muted">
                      {command.note}
                    </Text>
                  ) : null}
                </Stack>
              );
            })}
          </Stack>
        )}
      </Stack>
    </Card>
  );
}

function Provides({ item }: { item: PluginItem }) {
  const title = `${PROVIDES_LABEL[item.kind]}${item.provides.length > 0 ? ` (${item.provides.length})` : ""}`;
  return (
    <Stack gap={2}>
      <Heading level={3}>{title}</Heading>
      {item.provides.length === 0 ? (
        <Text tone="muted">
          {item.installed
            ? "It registers nothing in this environment."
            : `Adds nothing until it is installed. Once installed, the ${PROVIDES_LABEL[item.kind].toLowerCase()} it adds are listed here.`}
        </Text>
      ) : (
        <Stack direction="row" gap={2} wrap>
          {item.provides.map((key) => (
            <Badge key={key} quiet label={providedLabel(item.kind, key)} />
          ))}
        </Stack>
      )}
    </Stack>
  );
}
