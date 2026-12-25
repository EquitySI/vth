import { useNavigate } from "react-router-dom";
import { errorText } from "../api/cli";
import { installedTier, jsPluginAddress, type JsPluginItem } from "../api/plugins";
import { shownName, shownParts } from "../design/contract/pluginIds";
import { Badge, Button, Card, Heading, Notice, OwnerBadge, PluginId, Stack, Text } from "../design/primitives";
import { useJsPlugins } from "./useJsPlugins";

/** The installed JS plugins the catalog does not list (Spec 41 section 8.5): one installed from a path or another
 *  repository on a terminal. Each opens in its own tab; the page changes none of them. `exclude` holds the ids the
 *  catalog lists, which the list above shows with their buttons. */
export function JsPluginsPanel({ exclude }: { exclude: ReadonlySet<string> }) {
  const plugins = useJsPlugins();
  const navigate = useNavigate();
  if (plugins.isPending) {
    return null;
  }
  if (plugins.isError) {
    return (
      <Notice tone="danger" title="The installed JS plugins did not load" action={{ label: "Try again", onPress: () => void plugins.refetch() }}>
        {errorText(plugins.error)}
      </Notice>
    );
  }
  const others = plugins.data.filter((item) => !exclude.has(item.id));
  if (others.length === 0) {
    return null;
  }
  return (
    <Stack gap={2}>
      <Heading level={2}>Installed from elsewhere</Heading>
      <Text tone="muted">These JS plugins were installed on a terminal from a folder or another repository. The catalog does not list them, so they change only on a terminal.</Text>
      <Stack gap={2}>
        {others.map((item) => (
          <Row key={item.id} item={item} open={(address) => void navigate(address)} />
        ))}
      </Stack>
    </Stack>
  );
}

function Row({ item, open }: { item: JsPluginItem; open: (address: string) => void }) {
  const tier = installedTier(item);
  return (
    <Card
      title={item.title}
      actions={
        <Stack direction="row" gap={2} align="center" wrap>
          {item.status === "ok" ? <Badge label="Ready" tone="success" dot /> : <Badge label="Does not load" tone="danger" icon="alert" />}
          {item.status === "ok" ? <Button variant="secondary" label="Open" context={shownName(item.id, tier)} onPress={() => open(jsPluginAddress(item.id))} /> : null}
        </Stack>
      }
    >
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Text variant="mono" size="sm">
            <PluginId {...shownParts(item.id, tier)} />
          </Text>
          <OwnerBadge tier={tier} />
          <Text variant="mono" size="sm">{`${item.version}${item.commit ? ` (${item.commit.slice(0, 12)})` : ""}`}</Text>
        </Stack>
        {item.status === "ok" ? (
          <>
            <Text size="sm">{item.sends}</Text>
            <Stack direction="row" gap={2} wrap>
              {item.permissions.map((permission) => (
                <Badge key={permission} quiet label={permission} />
              ))}
              {item.connect.length === 0 ? <Badge quiet label="no network" /> : item.connect.map((origin) => <Badge key={origin} quiet label={`connect ${origin}`} />)}
            </Stack>
          </>
        ) : (
          <Text tone="muted">{item.error}</Text>
        )}
      </Stack>
    </Card>
  );
}
