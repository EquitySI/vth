import { useState } from "react";
import { useLocation, useParams } from "react-router-dom";
import { errorText } from "../api/cli";
import { Badge, Notice, Screen, Skeleton, Stack, Text } from "../design/primitives";
import { JsPluginFrame } from "./JsPluginFrame";
import { useJsPlugins } from "./useJsPlugins";

/** `/plugins/js/<name>?<query>`: one installed JS plugin in its own tab. The URL and its query are the view. */
export function JsPluginPage() {
  const { name = "" } = useParams();
  const { search } = useLocation();
  const plugins = useJsPlugins();
  const [title, setTitle] = useState<string | null>(null);
  const item = plugins.data?.find((row) => row.name === name);

  if (plugins.isPending) {
    return (
      <Screen title="Plugin">
        <Skeleton label="Loading the plugin" shape="rows" rows={3} />
      </Screen>
    );
  }
  if (plugins.isError) {
    return (
      <Screen title="Plugin">
        <Notice tone="danger" title="The JS plugins did not load" action={{ label: "Try again", onPress: () => void plugins.refetch() }}>
          {errorText(plugins.error)}
        </Notice>
      </Screen>
    );
  }
  if (!item) {
    return (
      <Screen title="Plugin">
        <Notice tone="warning" title={`No JS plugin named ${name} is installed`}>
          Install one with a command in a terminal; the Plugins page, tab JS plugins, shows the command.
        </Notice>
      </Screen>
    );
  }
  if (item.status !== "ok") {
    return (
      <Screen title={item.title}>
        <Notice tone="danger" title="This plugin does not load">
          {item.error ?? "Its manifest or files are not valid."}
        </Notice>
      </Screen>
    );
  }
  return (
    <Screen
      title={title ?? item.title}
      subtitle={`${item.name} ${item.version}`}
      aside={<Badge quiet label={item.connect.length === 0 ? "No network" : `Connects to ${item.connect.join(", ")}`} icon="lock" />}
    >
      <Stack gap={3}>
        <Text size="sm" tone="muted">
          {item.sends}
        </Text>
        <div style={{ height: "calc(100vh - 220px)", minHeight: 480 }}>
          <JsPluginFrame key={`${item.name}@${item.version}@${item.commit ?? ""}`} item={item} query={search} onTitle={setTitle} />
        </div>
      </Stack>
    </Screen>
  );
}
